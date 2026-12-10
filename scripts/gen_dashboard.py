#!/usr/bin/env python3
"""Generate the custom "SRE - Network & Container Health" dashboard.

Run from the repo root:  python3 scripts/gen_dashboard.py
Output: grafana/dashboards/sre-network-health.json (provisioned into Grafana).
"""

import json
import os

PROM = {"type": "prometheus", "uid": "prometheus"}
LOKI = {"type": "loki", "uid": "loki"}
OUT = os.path.join(os.path.dirname(__file__), "..", "grafana", "dashboards", "sre-network-health.json")


def target(expr, legend, ref="A", instant=False):
    t = {"refId": ref, "expr": expr, "legendFormat": legend}
    if instant:
        t["instant"] = True
    return t


def thresholds(steps):
    return {"mode": "absolute", "steps": steps}


def timeseries(idx, title, x, y, w, h, targets, unit="short", thresholds_steps=None, description=""):
    return {
        "id": idx,
        "type": "timeseries",
        "title": title,
        "description": description,
        "datasource": PROM,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": targets,
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                "custom": {
                    "drawStyle": "line",
                    "lineWidth": 1,
                    "fillOpacity": 8,
                    "showPoints": "never",
                    "thresholdsStyle": {"mode": "line" if thresholds_steps else "off"},
                },
                "thresholds": thresholds(thresholds_steps or [{"color": "transparent", "value": None}]),
                "min": 0,
            },
            "overrides": [],
        },
        "options": {
            "legend": {"displayMode": "list", "placement": "bottom", "calcs": ["lastNotNull"]},
            "tooltip": {"mode": "multi", "sort": "desc"},
        },
    }


def stat(idx, title, x, y, w, h, expr, legend, thresholds_steps, description=""):
    return {
        "id": idx,
        "type": "stat",
        "title": title,
        "description": description,
        "datasource": PROM,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": [target(expr, legend, "A", instant=True)],
        "fieldConfig": {
            "defaults": {
                "unit": "none",
                "thresholds": thresholds(thresholds_steps),
                "mappings": [],
            },
            "overrides": [],
        },
        "options": {
            "colorMode": "background",
            "graphMode": "none",
            "textMode": "value_and_name",
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
        },
    }


def logs(idx, title, x, y, w, h, queries, description=""):
    return {
        "id": idx,
        "type": "logs",
        "title": title,
        "description": description,
        "datasource": LOKI,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": queries,
        "options": {
            "showTime": True,
            "showLabels": True,
            "wrapLogMessage": True,
            "sortOrder": "Descending",
            "dedupStrategy": "none",
            "enableLogDetails": False,
        },
    }


panels = [
    # ---- row 1: synthetic probes ------------------------------------------
    stat(
        1, "Synthetic probes (last value)", 0, 0, 12, 8,
        "probe_success", "{{instance}}",
        [{"color": "red", "value": None}, {"color": "yellow", "value": 0.5}, {"color": "green", "value": 1}],
        description="0 = failing. Red probe + healthy Docker container = exactly the failure mode this stack watches for.",
    ),
    timeseries(
        2, "Probe duration", 12, 0, 12, 8,
        [target("probe_duration_seconds", "{{instance}}")],
        unit="s",
        thresholds_steps=[{"color": "transparent", "value": None}, {"color": "orange", "value": 1.0}],
        description="Latency per probed endpoint; sustained >1s fires BlackboxProbeSlow.",
    ),
    # ---- row 2: service SLOs -----------------------------------------------
    timeseries(
        3, "SLO error-budget burn rate (page=14.4x)", 0, 8, 12, 8,
        [
            target("slo:availability_burn:ratio_rate1h", "availability 1h", "A"),
            target("slo:availability_burn:ratio_rate6h", "availability 6h", "B"),
            target("slo:latency_burn:ratio_rate1h", "latency 1h", "C"),
            target("slo:latency_burn:ratio_rate6h", "latency 6h", "D"),
        ],
        unit="none",
        thresholds_steps=[{"color": "transparent", "value": None}, {"color": "orange", "value": 1.0}, {"color": "red", "value": 14.4}],
        description="Burn rate = error ratio / error budget. Fast burn fires at 14.4x (1h+5m), slow burn at 6x (6h+30m).",
    ),
    timeseries(
        4, "Availability error ratio (budget 0.1%)", 12, 8, 12, 8,
        [target("slo:availability_error:ratio_rate5m", "error ratio 5m")],
        unit="percentunit",
        thresholds_steps=[{"color": "transparent", "value": None}, {"color": "red", "value": 0.001}],
    ),
    timeseries(
        5, "HTTP p99 latency (SLO threshold 500 ms)", 0, 16, 12, 8,
        [target("histogram_quantile(0.99, sum by (le, service) (rate(http_request_duration_seconds_bucket{service=~\"$service\"}[5m])))", "{{service}} p99")],
        unit="s",
        thresholds_steps=[{"color": "transparent", "value": None}, {"color": "orange", "value": 0.5}],
    ),
    # ---- row 3: host network (USE) ------------------------------------------
    timeseries(
        6, "TCP retransmission ratio (alert >2%)", 12, 16, 12, 8,
        [target("rate(node_netstat_Tcp_RetransSegs[5m]) / rate(node_netstat_Tcp_OutSegs[5m])", "{{instance}}")],
        unit="percentunit",
        thresholds_steps=[{"color": "transparent", "value": None}, {"color": "red", "value": 0.02}],
        description="Packet loss signature: overlay/VPN issues, MTU mismatch, saturated uplinks.",
    ),
    timeseries(
        7, "Network drops (RX/TX)", 0, 24, 12, 8,
        [
            target("sum by (device) (rate(node_network_receive_drop_total{device!=\"lo\"}[5m]))", "RX {{device}}", "A"),
            target("sum by (device) (rate(node_network_transmit_drop_total{device!=\"lo\"}[5m]))", "TX {{device}}", "B"),
        ],
        unit="pps",
    ),
    timeseries(
        8, "Conntrack table usage (alert >90%)", 12, 24, 12, 8,
        [target("node_nf_conntrack_entries / node_nf_conntrack_entries_limit", "{{instance}}")],
        unit="percentunit",
        thresholds_steps=[{"color": "transparent", "value": None}, {"color": "orange", "value": 0.7}, {"color": "red", "value": 0.9}],
        description="Overflow silently drops NEW connections while containers stay 'healthy'.",
    ),
    # ---- row 4: containers & events ------------------------------------------
    timeseries(
        9, "Container health state (1=healthy 0.5=starting 0=unhealthy)", 0, 32, 12, 8,
        [target("container_health_state", "{{container}} ({{state}})")],
        unit="none",
        thresholds_steps=[{"color": "red", "value": None}, {"color": "yellow", "value": 0.4}, {"color": "green", "value": 0.8}],
        description="Sourced from the Docker event stream by docker-events-exporter.",
    ),
    timeseries(
        10, "Docker events by action (rate)", 12, 32, 12, 8,
        [target("sum by (action) (rate(docker_events_total[5m]))", "{{action}}")],
        unit="ops",
        description="health_status flips, die, oom, restart - the event audit trail.",
    ),
    # ---- row 5: logs ----------------------------------------------------------
    logs(
        11, "Logs (containers + docker events)", 0, 40, 24, 9,
        [
            {"refId": "A", "expr": '{job="docker-logs", service=~"$service"}'},
            {"refId": "B", "expr": '{job="docker-events"}'},
        ],
        description="Container stdout/stderr via Alloy plus the docker event audit stream. Demo blip messages appear here.",
    ),
]

dashboard = {
    "annotations": {
        "list": [
            {
                "builtIn": 1,
                "datasource": {"type": "grafana", "uid": "-- Grafana --"},
                "enable": True,
                "hide": True,
                "iconColor": "rgba(0, 211, 255, 1)",
                "name": "Annotations & Alerts",
                "type": "dashboard",
            }
        ]
    },
    "editable": True,
    "fiscalYearStartMonth": 0,
    "graphTooltip": 1,
    "id": None,
    "links": [],
    "panels": panels,
    "refresh": "30s",
    "schemaVersion": 42,
    "tags": ["sre", "network", "containers", "slo"],
    "templating": {
        "list": [
            {
                "name": "service",
                "label": "service",
                "type": "query",
                "datasource": PROM,
                "query": {"query": "label_values(http_requests_total, service)", "refId": "StandardVariableQuery"},
                "includeAll": True,
                "allValue": ".*",
                "multi": True,
                "refresh": 1,
                "current": {},
            }
        ]
    },
    "time": {"from": "now-6h", "to": "now"},
    "timepicker": {},
    "timezone": "browser",
    "title": "SRE - Network & Container Health",
    "uid": "sre-network-health",
    "version": 1,
    "weekStart": "",
}

os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w", encoding="utf-8") as fh:
    json.dump(dashboard, fh, indent=2)
print(f"wrote {os.path.abspath(OUT)} with {len(panels)} panels")
