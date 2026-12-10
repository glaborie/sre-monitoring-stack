# Runbook: BlackboxProbeFailed / SLODependencyProbeFastBurn

## Impact
A synthetic probe fails for 2m+. This is the most direct proof that the
NETWORK PATH to a dependency is broken - independent of anything the
container or its healthcheck claims. If probes fail while the container
reports healthy, you have the exact failure mode this stack was built for.

## Triage (ordered by likelihood, ~10 minutes total)
1. DNS first: is the internal DNS panel green (probe_scope="docker-dns")?
   - If red: Docker's embedded DNS (127.0.0.11) is failing. Check daemon
     logs, restart the daemon if stuck, inspect /etc/resolv.conf in containers.
2. Egress next: probe_scope="egress" (ICMP + DNS to 1.1.1.1) red = the host
   lost the internet. Check uplink, VPN, firewall/NAT.
3. Host-level causes: retransmits panel, drops panel, conntrack gauge.
   - conntrack ~100% -> node-conntrack-near-limit.md
   - retrans > 2% -> node-high-tcp-retransmits.md (MTU!)
4. Target-specific: `docker exec` into blackbox-exporter:
   `wget -S -O- --timeout=5 http://<target>` and read the exact error
   (connection refused = app down; timeout = black-hole -> MTU/firewall;
   5xx = app errors).
5. Check the Coroot service map (http://localhost:8888): per-connection
   failures, DNS latency and retransmits per container pair, zero
   instrumentation needed.

## Resolution
Fix per cause found (DNS, MTU, conntrack, firewall, app). Verify on the
probe panel; alerts auto-resolve. If the target service is intentionally
decommissioned, remove its probe from prometheus.yml / file_sd.

## Notes
probe_success == 0 for 2m = critical. Historical pattern:
"healthy container + failing probe" ~= DNS, MTU or conntrack in 90% of cases.
