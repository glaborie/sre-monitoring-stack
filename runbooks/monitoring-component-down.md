# Runbook: MonitoringComponentDown / PrometheusConfigReloadFailed

## Impact
Part of the observability system itself is blind. Treat as an incident:
during this window you have no SLO/probe/alert coverage for the affected
component. Never trust other green dashboards while this fires.

## Triage
1. `docker compose ps` - which container exited?
2. `docker compose logs <service> --tail 100`
3. Port conflicts? Check `ss -ltnp | grep -E '9090|9093|3000|3100'`.
4. Disk full? -> node-filesystem.md
5. If blackbox-exporter: did the ICMP probes lose NET_RAW (seccomp change)?

## Resolution
- After fixing config: `docker compose up -d <service>`.
- For PrometheusConfigReloadFailed: `docker compose logs prometheus | tail`
  shows the exact rule/config error; fix the YAML, then `make reload`.
- If a component is intentionally removed, remove it from the
  MonitoringComponentDown job regex in
  prometheus/rules/20-alerts-network-infra.yml.

## Notes
Self-monitoring is deliberately kept inside the same Prometheus; if
Prometheus itself is down, Alertmanager keeps repeating the alert via its
own group for 1h (repeat_interval on critical route).
