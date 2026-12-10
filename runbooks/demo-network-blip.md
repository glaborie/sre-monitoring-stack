# Runbook: DemoDependencyNetworkBlip (info)

## What this is
A scheduled simulation, not an incident: demo-dependency injects
latency/errors/black-holes for 40s every 90s while /healthz stays green.

## What to watch while it is active
- SLO burn rate panel climbs past 14.4x -> SLOAvailabilityFastBurn pages
- blackbox probes against /api/data and /upstream fail
- HTTP p99 latency exceeds the 500 ms threshold
- retransmits/conntrack stay green (the problem is simulated, not real)
- Loki logs: demo-dependency logs "network blip started"; demo-api logs
  request_id entries with upstream_status=null/503

## Purpose
Proves the stack detects network trouble that Docker healthchecks cannot
see. The container stays healthy the entire time.

## Tuning / disabling
Blip parameters are environment variables on the demo-dependency service in
docker-compose.demo.yml. Remove the demo overlay (and `make demo-off`) for
production use.
