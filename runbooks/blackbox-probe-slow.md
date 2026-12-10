# Runbook: BlackboxProbeSlow

## Impact
Probes consistently take > 1s for 10m. Nothing is broken yet; degradation
usually precedes failure. User-visible as "everything is sluggish".

## Triage
1. Which scope? (instance label). If egress probes are slow -> uplink
   saturation or ISP; if internal -> local resource contention.
2. Retransmission ratio and drops panels - degradation with packet loss.
3. Host CPU/IO saturation (Node Exporter Full dashboard): steal from
   overcommitted virtualization, disk thrash, conntrack churn.
4. App-side: pool saturation, GC pauses - check the target service's
   metrics in the docker-containers job / Coroot.

## Resolution
Address saturation (scale, pool tuning, MTU fixes). If the slowness is a
normal pattern (cold starts), tune the probe URL or add a lightweight
endpoint for probing instead of a heavy business endpoint.

## Notes
Threshold 1s in rule 40-alerts-synthetic.yml; adjust per SLO reality.
