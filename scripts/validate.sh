#!/usr/bin/env python3
"""Validate all local config files without Docker: YAML, JSON, Python syntax
and basic cross-checks (alertmanager tokens, prometheus rule names).
Run: ./scripts/validate.sh  (or make validate)"""

import glob
import json
import os
import py_compile
import sys

try:
    import yaml
except ImportError:
    print("PyYAML missing: pip install pyyaml   (validation is best-effort without it)")
    sys.exit(1)

ROOT = os.path.join(os.path.dirname(__file__), "..")
problems = []
checks = 0


def ok(msg):
    global checks
    checks += 1
    print(f"ok    {msg}")


def problem(msg):
    problems.append(msg)
    print(f"FAIL  {msg}")


# ---- YAML files ------------------------------------------------------------
yaml_files = [
    "docker-compose.yml", "docker-compose.coroot.yml", "docker-compose.demo.yml",
    "docker-compose.proxy.yml",
    "prometheus/prometheus.yml", "prometheus/blackbox/blackbox.yml",
    "prometheus/alertmanager/alertmanager.yml",
    "prometheus/rules/00-slo-recording.yml", "prometheus/rules/10-alerts-slo.yml",
    "prometheus/rules/20-alerts-network-infra.yml", "prometheus/rules/30-alerts-containers.yml",
    "prometheus/rules/40-alerts-synthetic.yml",
    "loki/loki.yml",
    "grafana/provisioning/datasources/datasources.yml",
    "grafana/provisioning/dashboards/dashboards.yml",
]
for rel in yaml_files:
    path = os.path.join(ROOT, rel)
    try:
        with open(path) as fh:
            yaml.safe_load(fh)
        ok(f"yaml {rel}")
    except FileNotFoundError:
        problem(f"missing {rel}")
    except Exception as exc:
        problem(f"yaml {rel}: {exc}")

# ---- JSON files ------------------------------------------------------------
for rel in ("prometheus/file_sd/demo-probes.json", "prometheus/file_sd/demo-probes.json.demo"):
    path = os.path.join(ROOT, rel)
    try:
        with open(path) as fh:
            json.load(fh)
        ok(f"json {rel}")
    except FileNotFoundError:
        problem(f"missing {rel}")
    except Exception as exc:
        problem(f"json {rel}: {exc}")

dash = os.path.join(ROOT, "grafana/dashboards/sre-network-health.json")
if os.path.exists(dash):
    try:
        with open(dash) as fh:
            d = json.load(fh)
        ok(f"json dashboard ({len(d.get('panels', []))} panels)")
    except Exception as exc:
        problem(f"json dashboard: {exc}")
else:
    problem("grafana/dashboards/sre-network-health.json missing - run scripts/gen_dashboard.py")

# ---- Python files ----------------------------------------------------------
for rel in ("events-exporter/events_exporter.py", "demo/api/app.py",
            "demo/dependency/app.py", "scripts/gen_dashboard.py"):
    path = os.path.join(ROOT, rel)
    try:
        py_compile.compile(path, doraise=True)
        ok(f"python {rel}")
    except Exception as exc:
        problem(f"python {rel}: {exc}")

# ---- cross checks ----------------------------------------------------------
am = os.path.join(ROOT, "prometheus/alertmanager/alertmanager.yml")
with open(am) as fh:
    text = fh.read()
    if "__SLACK_WEBHOOK_URL_PAGE__" not in text or "__SLACK_WEBHOOK_URL_WARN__" not in text:
        problem("alertmanager.yml lost its __TOKEN__ placeholders?")
    else:
        ok("alertmanager token placeholders present")
    am_cfg = yaml.safe_load(text)
    am_dir = os.path.dirname(am)
    unmatched = [p for p in am_cfg.get("templates", [])
                 if not glob.glob(os.path.join(am_dir, p.replace("/etc/alertmanager/", "", 1)))]
    if unmatched:
        problem(f"alertmanager template path matches nothing: {unmatched}")
    else:
        ok("alertmanager template paths resolve")

runbooks_expected = []
rules_dir = os.path.join(ROOT, "prometheus/rules")
alert_names = []
for fn in sorted(os.listdir(rules_dir)):
    if not fn.endswith(".yml"):
        continue
    with open(os.path.join(rules_dir, fn)) as fh:
        data = yaml.safe_load(fh)
    for group in data.get("groups", []):
        for rule in group.get("rules", []):
            if "alert" in rule:
                alert_names.append(rule["alert"])
                rb = rule.get("annotations", {}).get("runbook", "")
                if rb:
                    runbooks_expected.append(os.path.basename(rb))
ok(f"prometheus rules parse: {len(alert_names)} alerts defined")

missing_rb = sorted({rb for rb in runbooks_expected
                     if not os.path.exists(os.path.join(ROOT, "runbooks", rb))})
if missing_rb:
    problem(f"missing runbooks: {missing_rb}")
else:
    ok(f"all {len(set(runbooks_expected))} referenced runbooks exist")

# alertmanager templates referenced must exist
with open(am) as fh:
    am_text = fh.read()
tmpl = os.path.join(ROOT, "prometheus/alertmanager/templates.tmpl")
tmpl_text = open(tmpl).read() if os.path.exists(tmpl) else ""
for name in ("sre.title", "sre.text", "sre.email.subject", "sre.email.text"):
    if f'define "{name}"' not in tmpl_text:
        problem(f"template define {name} missing in templates.tmpl")
else:
    ok("alertmanager templates define all referenced names")

print()
if problems:
    print(f"{len(problems)} problem(s):")
    for p in problems:
        print(" -", p)
    sys.exit(1)
print(f"all {checks} checks passed")
