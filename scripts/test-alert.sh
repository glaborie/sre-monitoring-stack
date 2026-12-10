#!/usr/bin/env bash
# Fire a synthetic CRITICAL alert through Alertmanager to verify the full
# escalation path (grouping -> routing -> Slack page channel + email) without
# an actual incident.
#
# Usage: ./scripts/test-alert.sh [critical|warning]   (default: critical)
#
# Routing for this alert (prometheus/alertmanager/alertmanager.yml):
#   severity=critical -> oncall-critical -> SLACK_WEBHOOK_URL_PAGE, first
#                        notification ~10s after posting (group_wait), repeat 1h
#   severity=warning  -> warnings        -> SLACK_WEBHOOK_URL_WARN, first
#                        notification ~30s after posting, repeat 4h
#
# The alert stays firing for TEST_ALERT_TTL_MIN minutes (default 15) so it is
# still visible in the Alertmanager UI when you look, then auto-resolves and
# posts a green "resolved" message.
#
# The REAL end-to-end proof is the Slack message / email, NOT the UI: the UI
# displays alerts even when delivery fails. Delivery errors surface in
#   docker logs alertmanager
set -euo pipefail

AM="${ALERTMANAGER_URL:-http://127.0.0.1:9093}"
TTL_MIN="${TEST_ALERT_TTL_MIN:-15}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SEVERITY="${1:-critical}"
case "$SEVERITY" in
  critical|warning) ;;
  *) echo "usage: $0 [critical|warning]" >&2; exit 2 ;;
esac
# Unique service label so every run is a new alert group and actually notifies
# (Alertmanager dedupes same-labels alerts within repeat_interval).
SERVICE="demo-api-test-$(date +%s)"
export SERVICE
WEBHOOK_VAR="SLACK_WEBHOOK_URL_$( [[ "$SEVERITY" == critical ]] && echo PAGE || echo WARN )"

# Hint early when Slack cannot possibly work (empty webhook in .env).
if [[ -f "$ROOT/.env" ]] && ! grep -Eq "^${WEBHOOK_VAR}=.+" "$ROOT/.env"; then
  echo "NOTE  ${WEBHOOK_VAR} is empty in .env - Slack delivery will fail."
  echo "      You will see error lines in 'docker logs alertmanager'. The UI"
  echo "      and API checks below still verify acceptance and routing."
  echo
fi

read -r STARTS_AT ENDS_AT < <(TTL_MIN="$TTL_MIN" python3 - <<'PY'
import datetime, os
t = datetime.datetime.now(datetime.timezone.utc)
ttl = int(os.environ["TTL_MIN"])
print(t.strftime("%Y-%m-%dT%H:%M:%S.000000Z"),
      (t + datetime.timedelta(minutes=ttl)).strftime("%Y-%m-%dT%H:%M:%S.000000Z"))
PY
)

curl -fsS -o /dev/null -X POST "$AM/api/v2/alerts" \
  -H "Content-Type: application/json" \
  -d "[
    {
      \"labels\": {
        \"alertname\": \"SREStackTestAlert\",
        \"severity\": \"$SEVERITY\",
        \"service\": \"$SERVICE\",
        \"instance\": \"test-alert\"
      },
      \"annotations\": {
        \"summary\": \"Escalation path test alert ($SEVERITY)\",
        \"description\": \"If this shows up in the Slack channel and the on-call inbox, the notification pipeline works end to end. It auto-resolves after ${TTL_MIN} minutes.\",
        \"runbook\": \"runbooks/slo-burn-rate.md\"
      },
      \"startsAt\": \"$STARTS_AT\",
      \"endsAt\": \"$ENDS_AT\"
    }
  ]"

echo "test $SEVERITY alert accepted - verifying it is active in Alertmanager..."
sleep 1
curl -fsS "$AM/api/v2/alerts" | python3 -c '
import json, os, sys
alerts = json.load(sys.stdin)
hits = [a for a in alerts if a["labels"].get("service") == os.environ["SERVICE"]]
if not hits:
    print("  WARNING: not visible in /api/v2/alerts yet - refresh in a few seconds")
else:
    a = hits[0]
    print("  state:   %s" % a["status"]["state"])
    print("  endsAt:  %s (auto-resolves)" % a["endsAt"])
'

echo
echo "Where to verify:"
echo "  UI:     $AM/#/alerts - active now for ${TTL_MIN} min"
if [[ "$SEVERITY" == critical ]]; then
  echo "  Slack:  page channel (SLACK_WEBHOOK_URL_PAGE) gets the page ~10s from now,"
else
  echo "  Slack:  warn channel (SLACK_WEBHOOK_URL_WARN) gets the alert ~30s from now,"
fi
echo "          then a green 'resolved' message at ${TTL_MIN} min"
echo "  errors: docker logs alertmanager   (look for level=error notifier lines)"
echo "  hint:   shorter/longer window: TEST_ALERT_TTL_MIN=5 make test-alert"
