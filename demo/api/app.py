#!/usr/bin/env python3
"""
demo-api - the monitored service of the demo.

Behaviour worth noting:
- /healthz is a PURE liveness check (process up). It never touches the
  network. This is deliberate: it shows a container reporting `healthy`
  while its dependency path is broken.
- /api/data calls the demo-dependency service with a 2s timeout and one
  retry, then answers 503 on failure - exactly how a real service behaves.
- RED metrics (rate/errors/duration) for both itself and the dependency,
  plus structured JSON logs with a request_id per request.
- A background thread generates steady synthetic load (LOAD_RPS rps) so the
  SLO burn-rate alerts move without you hammering the endpoint.
"""

import json
import logging
import os
import sys
import threading
import time
import uuid

import requests
from flask import Flask, jsonify
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

SERVICE = os.environ.get("SERVICE_NAME", "demo-api")
UPSTREAM_URL = os.environ.get("UPSTREAM_URL", "http://demo-dependency:8001")
UPSTREAM_TIMEOUT = float(os.environ.get("UPSTREAM_TIMEOUT_S", "2.0"))
LOAD_RPS = float(os.environ.get("LOAD_RPS", "3"))
PORT = int(os.environ.get("PORT", "8000"))

REQUESTS = Counter("http_requests", "HTTP requests served", ["service", "route", "code"])
LATENCY = Histogram(
    "http_request_duration_seconds", "Request latency", ["service", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0),
)
DEP_REQUESTS = Counter("dependency_requests", "Calls to a dependency", ["service", "dependency", "code", "outcome"])
DEP_LATENCY = Histogram(
    "dependency_request_duration_seconds", "Dependency call latency", ["service", "dependency"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0),
)


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%SZ"),
            "level": record.levelname.lower(),
            "service": SERVICE,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key in ("request_id", "route", "status", "duration_ms", "upstream_status", "upstream_ms"):
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        return json.dumps(payload)


LOG = logging.getLogger("demo-api")
_handler = logging.StreamHandler(sys.stdout)
_handler.setFormatter(JsonFormatter())
LOG.setLevel(logging.INFO)
LOG.addHandler(_handler)
LOG.propagate = False
logging.getLogger("werkzeug").setLevel(logging.WARNING)

app = Flask(__name__)


def call_dependency():
    """Two attempts, then give up. Returns (upstream_status|None, elapsed_s)."""
    dep = "demo-dependency"
    start = time.perf_counter()
    for attempt in (1, 2):
        try:
            r = requests.get(f"{UPSTREAM_URL}/upstream", timeout=UPSTREAM_TIMEOUT)
            elapsed = time.perf_counter() - start
            DEP_LATENCY.labels(SERVICE, dep).observe(elapsed)
            outcome = "ok" if r.ok else "error"
            DEP_REQUESTS.labels(SERVICE, dep, str(r.status_code), outcome).inc()
            if r.ok:
                return r.status_code, elapsed
            if attempt == 2:
                return r.status_code, elapsed
        except requests.exceptions.Timeout:
            DEP_REQUESTS.labels(SERVICE, dep, "timeout", "timeout").inc()
            if attempt == 2:
                return None, time.perf_counter() - start
        except requests.exceptions.RequestException as exc:
            DEP_REQUESTS.labels(SERVICE, dep, "conn-error", "error").inc()
            LOG.info("dependency connection error: %s", exc.__class__.__name__)
            if attempt == 2:
                return None, time.perf_counter() - start
        time.sleep(0.2)
    return None, time.perf_counter() - start


@app.get("/healthz")
def healthz():
    # Liveness ONLY - never probe the dependency here. Read the README.
    return jsonify(status="ok")


@app.get("/api/data")
def api_data():
    rid = uuid.uuid4().hex[:12]
    start = time.perf_counter()
    upstream_status, dep_dt = call_dependency()
    total = time.perf_counter() - start
    code = 200 if upstream_status == 200 else 503
    REQUESTS.labels(SERVICE, "/api/data", str(code)).inc()
    LATENCY.labels(SERVICE, "/api/data").observe(total)
    LOG.info(
        "request served",
        extra={
            "request_id": rid,
            "route": "/api/data",
            "status": code,
            "duration_ms": round(total * 1000, 2),
            "upstream_status": upstream_status,
            "upstream_ms": round(dep_dt * 1000, 2),
        },
    )
    if code == 200:
        return jsonify(request_id=rid, status="ok", upstream_ms=round(dep_dt * 1000, 2))
    return jsonify(request_id=rid, error="dependency unavailable", upstream_status=upstream_status), 503


@app.get("/metrics")
def metrics():
    return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}


def load_loop():
    """Synthetic traffic so SLO burn rates move without manual load."""
    session = requests.Session()
    interval = 1.0 / max(LOAD_RPS, 0.1)
    while True:
        try:
            session.get(f"http://127.0.0.1:{PORT}/api/data", timeout=15)
        except Exception:  # noqa: BLE001
            pass
        time.sleep(interval)


if __name__ == "__main__":
    threading.Thread(target=load_loop, daemon=True).start()
    LOG.info("demo-api up on :%d (upstream=%s load=%.1frps)", PORT, UPSTREAM_URL, LOAD_RPS)
    app.run(host="0.0.0.0", port=PORT, threaded=True)
