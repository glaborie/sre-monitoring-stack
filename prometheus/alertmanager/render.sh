#!/bin/sh
# Render alertmanager.yml: substitute __TOKENS__ with values from the
# environment (set via docker-compose environment / .env).
# esc() doubles single quotes for YAML and escapes sed special chars (&, |,
# backslash) so webhook URLs, emails and passwords survive substitution.
set -eu

esc() { printf '%s' "$1" | sed "s/'/''/g" | sed 's/[&|\]/\\&/g'; }

SLACK_WEBHOOK_URL_PAGE="$(esc "${SLACK_WEBHOOK_URL_PAGE:-}")"
SLACK_WEBHOOK_URL_WARN="$(esc "${SLACK_WEBHOOK_URL_WARN:-}")"
SMTP_HOST="$(esc "${SMTP_HOST:-}")"
SMTP_PORT="$(esc "${SMTP_PORT:-587}")"
SMTP_FROM="$(esc "${SMTP_FROM:-sre-alerts@example.invalid}")"
SMTP_USER="$(esc "${SMTP_USER:-}")"
SMTP_PASS="$(esc "${SMTP_PASS:-}")"
# Alertmanager validates email addresses at config load: never let these be empty.
ALERT_EMAIL_PAGE="$(esc "${ALERT_EMAIL_PAGE:-disabled@example.invalid}")"
ALERT_EMAIL_WARN="$(esc "${ALERT_EMAIL_WARN:-disabled@example.invalid}")"

# Drop a receiver's Slack block when its webhook is unset, instead of
# configuring an invalid URL that fails every notification.
if [ -n "$SLACK_WEBHOOK_URL_PAGE" ]; then
  DROP_SLACK_PAGE='/^ *# BEGIN_SLACK_PAGE$/d; /^ *# END_SLACK_PAGE$/d'
else
  DROP_SLACK_PAGE='/^ *# BEGIN_SLACK_PAGE$/,/^ *# END_SLACK_PAGE$/d'
fi
if [ -n "$SLACK_WEBHOOK_URL_WARN" ]; then
  DROP_SLACK_WARN='/^ *# BEGIN_SLACK_WARN$/d; /^ *# END_SLACK_WARN$/d'
else
  DROP_SLACK_WARN='/^ *# BEGIN_SLACK_WARN$/,/^ *# END_SLACK_WARN$/d'
fi

# Drop email blocks when SMTP is unconfigured; otherwise every notification
# retries against an unreachable relay and spams delivery errors.
if [ -n "$SMTP_HOST" ]; then
  DROP_EMAIL_PAGE='/^ *# BEGIN_EMAIL_PAGE$/d; /^ *# END_EMAIL_PAGE$/d'
  DROP_EMAIL_WARN='/^ *# BEGIN_EMAIL_WARN$/d; /^ *# END_EMAIL_WARN$/d'
else
  DROP_EMAIL_PAGE='/^ *# BEGIN_EMAIL_PAGE$/,/^ *# END_EMAIL_PAGE$/d'
  DROP_EMAIL_WARN='/^ *# BEGIN_EMAIL_WARN$/,/^ *# END_EMAIL_WARN$/d'
fi

TEMPLATE="${ALERTMANAGER_TEMPLATE:-/etc/alertmanager/alertmanager.yml}"
OUT="${ALERTMANAGER_RENDER_OUT:-/tmp/alertmanager.yml}"

sed \
  -e "$DROP_SLACK_PAGE" \
  -e "$DROP_SLACK_WARN" \
  -e "$DROP_EMAIL_PAGE" \
  -e "$DROP_EMAIL_WARN" \
  -e "s|__SLACK_WEBHOOK_URL_PAGE__|${SLACK_WEBHOOK_URL_PAGE}|g" \
  -e "s|__SLACK_WEBHOOK_URL_WARN__|${SLACK_WEBHOOK_URL_WARN}|g" \
  -e "s|__SMTP_HOST__|${SMTP_HOST}|g" \
  -e "s|__SMTP_PORT__|${SMTP_PORT}|g" \
  -e "s|__SMTP_FROM__|${SMTP_FROM}|g" \
  -e "s|__SMTP_USER__|${SMTP_USER}|g" \
  -e "s|__SMTP_PASS__|${SMTP_PASS}|g" \
  -e "s|__ALERT_EMAIL_PAGE__|${ALERT_EMAIL_PAGE}|g" \
  -e "s|__ALERT_EMAIL_WARN__|${ALERT_EMAIL_WARN}|g" \
  "$TEMPLATE" > "$OUT"

if [ "${RENDER_ONLY:-0}" = "1" ]; then
  exit 0
fi

exec /bin/alertmanager \
  --config.file="$OUT" \
  --storage.path=/alertmanager \
  --web.external-url=http://localhost:9093/ \
  "$@"
