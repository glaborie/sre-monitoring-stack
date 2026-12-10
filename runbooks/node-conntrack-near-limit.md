# Runbook: NodeConntrackNearLimit

## Impact
The kernel connection-tracking table is > 90% full. When it fills, NEW
connections are silently dropped - your containers keep answering localhost
healthchecks while every external/egress connection fails. This is one of
the top causes of "everything says healthy but the network is dead".

## Triage (fast)
1. `conntrack -C` (or `cat /proc/sys/net/netfilter/nf_conntrack_count`) vs
   `cat /proc/sys/net/netfilter/nf_conntrack_max`.
2. Top talkers: `conntrack -L | awk '{print $7}' | sort | uniq -c | sort -rn`
3. Check for connection leaks: apps with short-lived HTTP clients not using
   pools, or a scan/DDoS.

## Resolution
- Immediate: raise limits (tune to your RAM; each entry ~300 bytes):
  sysctl -w net.netfilter.nf_conntrack_max=262144
  Persist in /etc/sysctl.d/99-conntrack.conf
- Real fix: find the leaking service (Coroot shows connection counts per
  container), add connection pooling / lower idle timeouts, or disable
  conntrack for trusted flows (NOTRACK rule in iptables raw table).

## Notes
Hard-threshold alert (critical) because overflow = instant outage.
