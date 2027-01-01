#!/usr/bin/env python3
"""
demo-dependency - the "flaky network" of the demo.

Every BLIP_PERIOD_S seconds it degrades for BLIP_DURATION_S seconds:
latency jumps to BLIP_LATENCY_MS, BLIP_ERROR_PCT%% of requests fail with 503
and BLACKHOLE_PROB of requests simply hang (the MTU/conntrack-style
black-hole where the client times out but the server is fine).

/healthz stays green the whole time (unless HEALTHZ_FAIL_AFTER_BLIPS is set,
which makes the container genuinely unhealthy after N blips - useful to see
the docker-events-exporter and ContainerUnhealthy alert in action).

This is the "container reports healthy but the network is broken" failure
mode, reproducibly.
"""

import json
import logging
import os
import random
import sys
import threading
import time

from flask import Flask, jsonify
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, generate_latest

SERVICE = os.environ.get("SERVICE_NAME", "demo-dependency")
PORT = int(os.environ.get("PORT", "8001"))

BASE_LATENCY_MS = float(os.environ.get("BASE_LATENCY_MS", "30"))
BASE_ERROR_PCT = float(os.environ.get("BASE_ERROR_PCT", "0"))
BLIP_MODE = os.environ.get("BLIP_MODE", "mixed")  # mixed | latency | errors | blackhole
BLIP_PERIOD_S = float(os.environ.get("BLIP_PERIOD_S", "90"))
BLIP_DURATION_S = float(os.environ.get("BLIP_DURATION_S", "40"))
BLIP_ERROR_PCT = float(os.environ.get("BLIP_ERROR_PCT", "70"))
BLIP_LATENCY_MS = float(os.environ.get("BLIP_LATENCY_MS", "1200"))
BLACKHOLE_PROB = float(os.environ.get("BLACKHOLE_PROB", "0.30"))
HEALTHZ_FAIL_AFTER_BLIPS = int(os.environ.get("HEALTHZ_FAIL_AFTER_BLIPS", "0"))

BLIP_ACTIVE = Gauge("dependency_blip_active", "1 while a simulated network blip is ongoing")
BLIPS_TOTAL = Counter("dependency_blips_total", "Number of simulated blips injected")
UPSTREAM_REQUESTS = Counter("upstream_requests", "Upstream endpoint outcomes", ["service", "outcome"])

STATE = {"active": False, "blips_seen": 0}
STATE_LOCK = threading.Lock()


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%SZ"),
            "level": record.levelname.lower(),
            "service": SERVICE,
            "msg": record.getMessage(),
        }
        for key in ("event", "mode", "error_pct", "latency_ms", "blackhole_prob"):
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        return json.dumps(payload)


LOG = logging.getLogger("demo-dependency")
_handler = logging.StreamHandler(sys.stdout)
_handler.setFormatter(JsonFormatter())
LOG.setLevel(logging.INFO)
LOG.addHandler(_handler)
LOG.propagate = False
logging.getLogger("werkzeug").setLevel(logging.WARNING)

app = Flask(__name__)


def blip_loop():
    while True:
        time.sleep(max(0.0, BLIP_PERIOD_S - BLIP_DURATION_S))
        with STATE_LOCK:
            STATE["active"] = True
        BLIP_ACTIVE.set(1)
        BLIPS_TOTAL.inc()
        LOG.info(
            "network blip started",
            extra={"event": "blip_start", "mode": BLIP_MODE, "error_pct": BLIP_ERROR_PCT,
                   "latency_ms": BLIP_LATENCY_MS, "blackhole_prob": BLACKHOLE_PROB},
        )
        time.sleep(BLIP_DURATION_S)
        with STATE_LOCK:
            STATE["active"] = False
            STATE["blips_seen"] += 1
        BLIP_ACTIVE.set(0)
        LOG.info("network blip over - everything back to normal", extra={"event": "blip_end"})


def is_active():
    with STATE_LOCK:
        return STATE["active"]


@app.get("/healthz")
def healthz():
    # Always green during blips: the process is fine, the network is not.
    if HEALTHZ_FAIL_AFTER_BLIPS > 0 and STATE["blips_seen"] >= HEALTHZ_FAIL_AFTER_BLIPS:
        return jsonify(status="unhealthy-by-configuration", blips_seen=STATE["blips_seen"]), 500
    return jsonify(status="ok", blip_active=is_active())


@app.get("/upstream")
def upstream():
    active = is_active()
    latency_ms = BASE_LATENCY_MS + (BLIP_LATENCY_MS if active else 0.0)
    time.sleep(latency_ms / 1000.0)

    if active and BLIP_MODE in ("mixed", "errors") and random.random() * 100 < BLIP_ERROR_PCT:
        UPSTREAM_REQUESTS.labels(SERVICE, "error").inc()
        return jsonify(status="error", detail="simulated network error (503)"), 503

    if active and BLIP_MODE in ("mixed", "blackhole") and random.random() < BLACKHOLE_PROB:
        UPSTREAM_REQUESTS.labels(SERVICE, "blackhole").inc()
        LOG.info("black-holing connection: server hangs, client times out")
        time.sleep(10)  # outlast any sane client timeout
        return jsonify(status="ok", detail="response arrives too late for the client"), 200

    UPSTREAM_REQUESTS.labels(SERVICE, "ok").inc()
    return jsonify(status="ok", latency_ms=latency_ms, blip_active=active)


@app.get("/metrics")
def metrics():
    return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}


if __name__ == "__main__":
    threading.Thread(target=blip_loop, daemon=True).start()
    LOG.info(
        "demo-dependency up on :%d (base_latency=%.0fms blips: mode=%s period=%.0fs duration=%.0fs)",
        PORT, BASE_LATENCY_MS, BLIP_MODE, BLIP_PERIOD_S, BLIP_DURATION_S,
    )
    app.run(host="0.0.0.0", port=PORT, threaded=True)
