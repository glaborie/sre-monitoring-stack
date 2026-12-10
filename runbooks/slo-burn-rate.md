# Runbook: SLO burn rate alerts (availability / latency / dependency probes)

## Impact
Users are (fast burn) or will soon be (slow burn) experiencing errors or
timeouts. The container may still report `healthy` - the SLO is the
user-facing truth, Docker health is not.

## Triage (first 5 minutes)
1. Grafana -> "SRE - Network & Container Health" -> SLO burn rate panel.
2. Identify which SLO burns (availability, latency or dependency probes) and
   which window tier fired.
3. Cross-check in parallel: probe panel, TCP retransmits, conntrack, drops.
4. Grafana Explore -> Loki: `{service="demo-api"} | json` for the failing
   request_ids and upstream statuses.

## Common causes, in order of likelihood
- dependency unreachable (probe also failing) -> follow
  blackbox-probe-failed.md
- retransmits > 2% (MTU mismatch, overlay/VPN packet loss) ->
  node-high-tcp-retransmits.md
- conntrack > 90% -> node-conntrack-near-limit.md
- OOM killed a service -> container-oom-killed.md
- real application regression (recent deploy?) -> rollback while diagnosing.

## Resolution
Fix the underlying cause; alerts auto-resolve once the burn rate drops below
threshold on BOTH windows. Never "fix" by widening the SLO budget.

## Notes
Fast burn = page now. Slow burn = investigate today. Ticket burn = backlog.
SLO definitions and windows: prometheus/rules/00-slo-recording.yml.
