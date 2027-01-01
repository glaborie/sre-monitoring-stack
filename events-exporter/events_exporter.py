#!/usr/bin/env python3
"""
docker-events-exporter

Turns the Docker event stream into two useful things:

  1. Prometheus metrics  -> container health transitions are ALERTABLE
     - container_health_state{container,state}   1=healthy 0.5=starting 0=unhealthy
     - container_health_last_change_seconds{container}
     - docker_events_total{event_type,action,container}
  2. Loki log lines      -> events are SEARCHABLE next to container logs

Rationale: `docker inspect` state lives outside Prometheus; a container that
flips healthy->unhealthy at 03:00 should show up as an alert AND as a
timestamped event you can correlate with logs. Stdlib only.

Docker events used: health_status (healthy/unhealthy/starting), die, oom,
start, stop, restart, kill, destroy.
"""

import http.client
import http.server
import json
import logging
import os
import queue
import socket
import sys
import threading
import time
import urllib.parse
import urllib.request

DOCKER_SOCKET = os.environ.get("DOCKER_SOCKET", "/var/run/docker.sock")
METRICS_PORT = int(os.environ.get("METRICS_PORT", "9134"))
LOKI_URL = os.environ.get("LOKI_URL", "http://loki:3100/loki/api/v1/push")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
    stream=sys.stdout,
)
LOG = logging.getLogger("events-exporter")

# Docker health states -> numeric gauge value
STATE_VALUE = {
    "healthy": 1.0,
    "starting": 0.5,
    "unhealthy": 0.0,
    "no-healthcheck": 1.0,  # treat as fine; those containers rely on other signals
}

LOCK = threading.Lock()
EVENT_COUNTERS = {}          # (event_type, action, container) -> count
HEALTH_STATE = {}            # container -> state string
HEALTH_LAST_CHANGE = {}      # container -> epoch seconds
LAST_EVENT_TS = 0.0
EVENT_STREAM_CONNECTED = False
START_TS = time.time()

LOKI_QUEUE: "queue.Queue[tuple]" = queue.Queue(maxsize=2000)


# --------------------------------------------------------------------------- #
# Docker API over the unix socket
# --------------------------------------------------------------------------- #
class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path):
        super().__init__("localhost")
        self._socket_path = socket_path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(3600)
        self.sock.connect(self._socket_path)


def docker_request(method, path):
    conn = UnixHTTPConnection(DOCKER_SOCKET)
    conn.request(method, path)
    return conn.getresponse()


def snapshot_container_health():
    """Seed the gauge with the current state so alerts work right after start."""
    try:
        # Running containers only: exited containers keep their last Health
        # status in Docker inspect and would otherwise stay "unhealthy" forever.
        resp = docker_request("GET", "/containers/json")
        containers = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        LOG.error("initial container list failed: %s", exc)
        return
    for c in containers:
        name = (c.get("Names") or ["unknown"])[0].lstrip("/")
        cid = c.get("Id", "")
        state = "no-healthcheck"
        try:
            detail = json.loads(docker_request("GET", f"/containers/{cid}/json").read().decode("utf-8"))
            state = (detail.get("State") or {}).get("Health", {}).get("Status") or "no-healthcheck"
        except Exception as exc:  # noqa: BLE001
            LOG.warning("inspect %s failed: %s", name, exc)
        with LOCK:
            HEALTH_STATE[name] = state
            HEALTH_LAST_CHANGE[name] = START_TS
        LOG.info("initial state: %s -> %s", name, state)


def event_loop():
    """Consume `GET /events` forever; reconnect on any error."""
    global LAST_EVENT_TS
    filters = urllib.parse.urlencode({"filters": json.dumps({"type": ["container"]})})
    while True:
        with LOCK:
            EVENT_STREAM_CONNECTED = False
        try:
            resp = docker_request("GET", f"/events?{filters}")
            if resp.status != 200:
                raise RuntimeError(f"/events returned {resp.status}")
            with LOCK:
                EVENT_STREAM_CONNECTED = True
            for raw_line in resp:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    continue
                handle_event(ev)
        except Exception as exc:  # noqa: BLE001
            LOG.error("event stream broken (%s); reconnecting in 2s", exc)
            time.sleep(2.0)


def handle_event(ev):
    global LAST_EVENT_TS
    event_type = ev.get("Type", "unknown")
    action = ev.get("Action", "unknown")
    attrs = (ev.get("Actor") or {}).get("Attributes") or {}
    container = attrs.get("name") or (ev.get("from") or "unknown")
    image = attrs.get("image", "")
    ts = float(ev.get("time", time.time()))
    exit_code = attrs.get("exitCode", "")

    with LOCK:
        LAST_EVENT_TS = ts
        EVENT_COUNTERS[(event_type, action, container)] = EVENT_COUNTERS.get((event_type, action, container), 0) + 1

    # health_status events carry the state in the action: "health_status: healthy"
    if action.startswith("health_status"):
        state = action.split(":", 1)[1].strip() if ":" in action else "starting"
        if state not in STATE_VALUE:
            state = "starting"
        with LOCK:
            HEALTH_STATE[container] = state
            HEALTH_LAST_CHANGE[container] = ts
        LOG.info("%s health -> %s", container, state)

    if action in ("destroy", "die", "stop", "kill", "oom"):
        with LOCK:
            HEALTH_STATE.pop(container, None)
            HEALTH_LAST_CHANGE.pop(container, None)

    if action in ("die", "oom", "kill"):
        LOG.warning("container %s action=%s exitCode=%s", container, action, exit_code)

    push_to_loki(
        ts,
        {"job": "docker-events", "container": container},
        json.dumps(
            {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ts)) + "Z",
                "level": "warning" if action in ("die", "oom", "kill") or action.endswith("unhealthy") else "info",
                "msg": "docker event",
                "event_type": event_type,
                "action": action,
                "container": container,
                "image": image,
                "exit_code": exit_code,
            }
        ),
    )


# --------------------------------------------------------------------------- #
# Loki push (fire-and-forget, bounded queue)
# --------------------------------------------------------------------------- #
def push_to_loki(ts, labels, line):
    ns = str(int(ts * 1e9))
    try:
        LOKI_QUEUE.put_nowait((labels, [(ns, line)]))
    except queue.Full:
        LOG.warning("loki queue full, dropping event line")


def loki_worker():
    while True:
        try:
            labels, values = LOKI_QUEUE.get(timeout=2)
        except queue.Empty:
            continue
        body = json.dumps({"streams": [{"stream": labels, "values": values}]}).encode("utf-8")
        req = urllib.request.Request(
            LOKI_URL, data=body, headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=3) as r:
                if r.status not in (200, 204):
                    LOG.warning("loki push status %s", r.status)
        except Exception as exc:  # noqa: BLE001
            LOG.warning("loki push failed (%s) - dropping %d lines", exc, len(values))


# --------------------------------------------------------------------------- #
# Metrics endpoint
# --------------------------------------------------------------------------- #
def escape_label(v):
    return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class MetricsHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # keep quiet
        pass

    def _send(self, code, body, ctype="text/plain; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/metrics":
            self._send(200, render_metrics().encode("utf-8"))
        elif self.path == "/healthz":
            with LOCK:
                age = time.time() - LAST_EVENT_TS if LAST_EVENT_TS else time.time() - START_TS
            body = json.dumps({"status": "ok", "last_event_age_s": round(age, 1)}).encode("utf-8")
            self._send(200, body, "application/json")
        else:
            self._send(404, b"not found\n")


def render_metrics():
    out = []
    out.append("# HELP docker_events_total Docker events observed by type, action and container.")
    out.append("# TYPE docker_events_total counter")
    with LOCK:
        for (etype, action, container), count in sorted(EVENT_COUNTERS.items()):
            out.append(
                'docker_events_total{event_type="%s",action="%s",container="%s"} %d'
                % (escape_label(etype), escape_label(action), escape_label(container), count)
            )
        out.append("# HELP container_health_state Docker health state: 1=healthy 0.5=starting 0=unhealthy.")
        out.append("# TYPE container_health_state gauge")
        for container, state in sorted(HEALTH_STATE.items()):
            out.append(
                'container_health_state{container="%s",state="%s"} %s'
                % (escape_label(container), escape_label(state), STATE_VALUE.get(state, 1.0))
            )
        out.append("# HELP container_health_last_change_seconds Unix time of last health transition.")
        out.append("# TYPE container_health_last_change_seconds gauge")
        for container, ts in sorted(HEALTH_LAST_CHANGE.items()):
            out.append('container_health_last_change_seconds{container="%s"} %.0f' % (escape_label(container), ts))
        out.append("# HELP events_exporter_last_event_age_seconds Seconds since last docker event.")
        out.append("# TYPE events_exporter_last_event_age_seconds gauge")
        age = (time.time() - LAST_EVENT_TS) if LAST_EVENT_TS else (time.time() - START_TS)
        out.append("events_exporter_last_event_age_seconds %.1f" % age)
        out.append("# HELP events_exporter_event_stream_connected 1 while reading the Docker event stream, 0 while reconnecting.")
        out.append("# TYPE events_exporter_event_stream_connected gauge")
        out.append("events_exporter_event_stream_connected %d" % (1 if EVENT_STREAM_CONNECTED else 0))
        out.append("# HELP events_exporter_up Exporter alive.")
        out.append("# TYPE events_exporter_up gauge")
        out.append("events_exporter_up 1")
    return "\n".join(out) + "\n"


def main():
    LOG.info("starting: docker socket=%s loki=%s port=%d", DOCKER_SOCKET, LOKI_URL, METRICS_PORT)
    threading.Thread(target=loki_worker, daemon=True).start()
    snapshot_container_health()
    threading.Thread(target=event_loop, daemon=True).start()

    server = http.server.ThreadingHTTPServer(("0.0.0.0", METRICS_PORT), MetricsHandler)
    LOG.info("metrics on :%d/metrics", METRICS_PORT)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()
