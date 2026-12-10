#!/usr/bin/env bash
# Quick health probe of every stack component (run after `make up`).
set -uo pipefail

pass=0; fail=0; warn=0
check() {  # name url required [hint]
  local name="$1" url="$2" required="$3" hint="${4:-optional component not running?}"
  if curl -fsS -k --max-time 5 -o /dev/null "$url" 2>/dev/null; then
    echo "PASS  $name"; pass=$((pass+1))
  elif [[ "$required" == "yes" ]]; then
    echo "FAIL  $name  ($url)"; fail=$((fail+1))
  else
    echo "WARN  $name  ($url) - $hint"; warn=$((warn+1))
  fi
}

check "prometheus"        "http://127.0.0.1:9090/-/healthy"        yes
check "alertmanager"      "http://127.0.0.1:9093/-/healthy"        yes
check "grafana"           "http://127.0.0.1:3000/api/health"       yes
check "loki"              "http://127.0.0.1:3100/ready"            yes
check "blackbox"          "http://127.0.0.1:9115/-/healthy"        yes
check "events-exporter"   "http://127.0.0.1:9134/healthz"          yes
check "node-exporter"     "http://127.0.0.1:9100/metrics"          yes
check "cadvisor"          "http://127.0.0.1:8081/healthz"          yes
check "coroot (eBPF)"     "http://127.0.0.1:8888/"                 no  "coroot overlay not in COMPOSE_FILE? (see .env.example)"
check "demo-dependency"   "http://127.0.0.1:8881/healthz"          no  "demo overlay not in COMPOSE_FILE? (see .env.example)"
check "demo-api"          "http://127.0.0.1:8882/healthz"          no  "demo overlay not in COMPOSE_FILE? (see .env.example)"
check "portainer"         "https://127.0.0.1:9443/"                no  "optional UI (self-signed cert)"
check "arcane"            "http://127.0.0.1:3552/api/health"       no  "ARCANE_ENCRYPTION_KEY missing in .env?"

echo
echo "summary: $pass pass, $fail fail, $warn warn"
[[ $fail -eq 0 ]] || exit 1
