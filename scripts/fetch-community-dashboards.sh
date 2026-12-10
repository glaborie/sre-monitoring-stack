#!/usr/bin/env bash
# Download well-known community dashboards from grafana.com into
# grafana/dashboards-community/ (provisioned into the "Community" folder).
# Fails soft: a missing dashboard prints a warning and continues.
set -uo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/grafana/dashboards-community"
mkdir -p "$DIR"

# grafana.com dashboard IDs
DASHBOARDS=(
  "1860:node-exporter-full"      # Node Exporter Full
  "10566:cadvisor"               # Docker and OS metrics (cAdvisor + node_exporter)
  "13646:blackbox-exporter"      # Blackbox Exporter
  "13407:loki"                   # Loki
  "9578:alertmanager"            # Alertmanager
)

fetch_one() {
  local id="$1" name="$2" out
  out="$DIR/$name.json"
  # skip if already fetched today's revision
  if [[ -s "$out" ]]; then
    echo "ok   (cached) $name"
    return 0
  fi
  if curl -fsSL --max-time 30 "https://grafana.com/api/dashboards/${id}/revisions/latest/download" -o "$out"; then
    if python3 -m json.tool "$out" > /dev/null 2>&1; then
      echo "ok            $name ($id)"
      return 0
    fi
    rm -f "$out"
  fi
  echo "WARN          could not fetch $name ($id) - continuing without it"
  return 0
}

for item in "${DASHBOARDS[@]}"; do
  fetch_one "${item%%:*}" "${item##*:}"
done
echo "community dashboards ready in $DIR"
