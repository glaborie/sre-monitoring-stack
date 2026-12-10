# Runbook: Watchdog / AlertmanagerNotificationsFailing / DockerEventsExporterSilent / CoreProbeTargetsMissing / PrometheusRuleEvaluationFailures

## Impact
The alerting pipeline itself cannot be trusted. An alert that does not
exist cannot fire: container alerts depend on the docker-events exporter,
probe alerts on blackbox series, SLO alerts on rule evaluation, and all of
them on Notification delivery.

## Triage
1. Is `Watchdog` present and firing in the Alertmanager UI
   (http://localhost:9093)? Absent = Prometheus or its -> AM path is dead.
2. `make test-alert` - full path Prometheus -> Alertmanager -> Slack page
   webhook. `make test-warn` for the warning channel.
3. `docker logs alertmanager --tail 100` - SMTP/webhook errors, bad config.
4. Prometheus: `alertmanager_notifications_failed_total` grouped by
   `integration`; a non-zero rate means that channel is rejected/failing.
5. `http://localhost:9090/rules` - rule groups in error, and
   `prometheus_rule_evaluation_failures_total`.
6. `http://localhost:9090/targets` - is `docker-events` / the blackbox jobs
   present at all? A missing job (not a failing target) is the `absent()`
   case: restore it in `prometheus/prometheus.yml`.

## Resolution
- Config error: fix the YAML, then `make reload` (Prometheus) or
  `docker compose restart alertmanager`.
- Slack webhook rejected/rotated: update `SLACK_WEBHOOK_URL_*` in `.env`,
  restart alertmanager (render.sh runs at startup).
- Empty webhook URLs in `.env` by design? Then
  AlertmanagerNotificationsFailing is telling the truth - configure a
  channel or remove the channel from the receiver.
- Intentionally removed a target/job? Update the corresponding rule in
  `prometheus/rules/50-alerts-meta.yml` so it stops expecting it.

## Notes
Watchdog is routed to the `"null"` receiver and produces no Slack message.
For a true external dead-man switch, point healthchecks.io (or similar) at
the Alertmanager webhook receiver and route Watchdog there instead.
