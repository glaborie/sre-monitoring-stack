#!/usr/bin/env python3
"""Validate all local config files without Docker: YAML, JSON, Python syntax
and basic cross-checks (alertmanager tokens, prometheus rule names).
Run: ./scripts/validate.sh  (or make validate)"""

import glob
import json
import os
import py_compile
import subprocess
import sys
import tempfile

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
    "prometheus/rules/40-alerts-synthetic.yml", "prometheus/rules/50-alerts-meta.yml",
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
tmpl = os.path.join(ROOT, "prometheus/alertmanager/templates.tmpl")
tmpl_text = open(tmpl).read() if os.path.exists(tmpl) else ""
missing_templates = [name for name in ("sre.title", "sre.text", "sre.email.subject", "sre.email.text")
                     if f'define "{name}"' not in tmpl_text]
if missing_templates:
    problem(f"alertmanager templates missing: {missing_templates}")
else:
    ok("alertmanager templates define all referenced names")

# render.sh: secret escaping and optional Slack blocks
render_sh = os.path.join(ROOT, "prometheus/alertmanager/render.sh")
template = os.path.join(ROOT, "prometheus/alertmanager/alertmanager.yml")
tokens = ("__SMTP_HOST__", "__SMTP_PORT__", "__SMTP_FROM__", "__SMTP_USER__",
          "__SMTP_PASS__", "__ALERT_EMAIL_PAGE__", "__ALERT_EMAIL_WARN__",
          "__SLACK_WEBHOOK_URL_PAGE__", "__SLACK_WEBHOOK_URL_WARN__")
for label, webhooks, expect_slack, smtp_host in (
    ("quote escaping",
     {"SLACK_WEBHOOK_URL_PAGE": "https://hooks.example/x?a=1&b=2",
      "SLACK_WEBHOOK_URL_WARN": "https://hooks.example/y?c=3&d=4"}, True, "smtp.example.com"),
    ("unset webhooks", {}, False, None),
):
    with tempfile.NamedTemporaryFile(suffix=".yml", delete=False) as tmp:
        out = tmp.name
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("SLACK_WEBHOOK_URL_", "SMTP_", "ALERT_EMAIL_"))}
    env.update({"ALERTMANAGER_TEMPLATE": template, "ALERTMANAGER_RENDER_OUT": out,
                "RENDER_ONLY": "1", "SMTP_PASS": "p@ss'word&|\\x", **webhooks})
    if smtp_host:
        env["SMTP_HOST"] = smtp_host
    try:
        proc = subprocess.run(["sh", render_sh], env=env, capture_output=True, text=True)
        if proc.returncode != 0:
            problem(f"render.sh failed ({label}): {proc.stderr.strip()}")
            continue
        with open(out) as fh:
            rendered = fh.read()
        try:
            cfg = yaml.safe_load(rendered)
        except Exception as exc:
            problem(f"render.sh output is not valid YAML ({label}): {exc}")
            continue
        leftover = [t for t in tokens if t in rendered]
        if leftover:
            problem(f"render.sh left placeholders ({label}): {leftover}")
        elif cfg["global"]["smtp_auth_password"] != "p@ss'word&|\\x":
            problem(f"render.sh mangled SMTP_PASS ({label}): {cfg['global']['smtp_auth_password']!r}")
        elif expect_slack and not all(
                any("slack_configs" in r for r in cfg["receivers"] if r["name"] == n)
                for n in ("oncall-critical", "warnings")):
            problem(f"render.sh dropped slack_configs ({label})")
        elif not expect_slack and any("slack_configs" in r for r in cfg["receivers"]):
            problem(f"render.sh kept slack_configs with webhooks unset ({label})")
        elif not smtp_host and any("email_configs" in r for r in cfg["receivers"]):
            problem(f"render.sh kept email_configs with SMTP_HOST unset ({label})")
        elif smtp_host and not all(
                any("email_configs" in r for r in cfg["receivers"] if r["name"] == n)
                for n in ("oncall-critical", "warnings")):
            problem(f"render.sh dropped email_configs ({label})")
        else:
            ok(f"alertmanager render ({label})")
    finally:
        os.unlink(out)

print()
if problems:
    print(f"{len(problems)} problem(s):")
    for p in problems:
        print(" -", p)
    sys.exit(1)
print(f"all {checks} checks passed")
