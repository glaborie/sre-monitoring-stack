#!/bin/sh
# Render alertmanager.yml: substitute __TOKENS__ with values from the
# environment (set via docker-compose environment / .env).
# esc() doubles single quotes for YAML and escapes sed special chars (&, |,
# backslash) so webhook URLs, emails and passwords survive substitution.
set -eu

esc() { printf '%s' "$1" | sed "s/'/''/g" | sed 's/[&|\]/\\&/g'; }

SLACK_WEBHOOK_URL_PAGE="$(esc "${SLACK_WEBHOOK_URL_PAGE:-http://slack.invalid/unset}")"
SLACK_WEBHOOK_URL_WARN="$(esc "${SLACK_WEBHOOK_URL_WARN:-http://slack.invalid/unset}")"
SMTP_HOST="$(esc "${SMTP_HOST:-}")"
SMTP_PORT="$(esc "${SMTP_PORT:-587}")"
SMTP_FROM="$(esc "${SMTP_FROM:-sre-alerts@example.invalid}")"
SMTP_USER="$(esc "${SMTP_USER:-}")"
SMTP_PASS="$(esc "${SMTP_PASS:-}")"
# Alertmanager validates email addresses at config load: never let these be empty.
ALERT_EMAIL_PAGE="$(esc "${ALERT_EMAIL_PAGE:-disabled@example.invalid}")"
ALERT_EMAIL_WARN="$(esc "${ALERT_EMAIL_WARN:-disabled@example.invalid}")"

sed \
  -e "s|__SLACK_WEBHOOK_URL_PAGE__|${SLACK_WEBHOOK_URL_PAGE}|g" \
  -e "s|__SLACK_WEBHOOK_URL_WARN__|${SLACK_WEBHOOK_URL_WARN}|g" \
  -e "s|__SMTP_HOST__|${SMTP_HOST}|g" \
  -e "s|__SMTP_PORT__|${SMTP_PORT}|g" \
  -e "s|__SMTP_FROM__|${SMTP_FROM}|g" \
  -e "s|__SMTP_USER__|${SMTP_USER}|g" \
  -e "s|__SMTP_PASS__|${SMTP_PASS}|g" \
  -e "s|__ALERT_EMAIL_PAGE__|${ALERT_EMAIL_PAGE}|g" \
  -e "s|__ALERT_EMAIL_WARN__|${ALERT_EMAIL_WARN}|g" \
  /etc/alertmanager/alertmanager.yml > /tmp/alertmanager.yml

exec /bin/alertmanager \
  --config.file=/tmp/alertmanager.yml \
  --storage.path=/alertmanager \
  --web.external-url=http://localhost:9093/ \
  "$@"
