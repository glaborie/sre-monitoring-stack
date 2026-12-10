# Runbook: NodeHighTcpRetransmits

## Impact
Retransmissions > 2% for 10m. Connections still work but are degraded; this
is the classic precursor of the "healthy container, broken network" incident.

## Triage
1. `ss -s` and `netstat -s | grep -i retrans` on the host for totals.
2. Check which flows retransmit: `ss -ti state established` (look at retrans
   counters per socket).
3. Coroot UI (http://localhost:8888) -> service map -> retransmission stats
   per connection; it shows WHICH pair of containers loses packets.

## Common causes
- MTU mismatch: pings succeed, large payloads hang. Test:
  `ping -M do -s 1400 <peer>` and lower; typical with VXLAN/overlay/VPN.
- Packet loss on a physical/virtual uplink: check NIC errors
  (`ip -s link`), switch port, hypervisor.
- egress congestion / ISP issues: compare with the egress probes
  (probe_scope="egress" in Prometheus).

## Resolution
Fix MTU (clamp TCP MSS, align interface MTUs), repair NIC/uplink, or scale
bandwidth. If caused by a remote peer, consider retries/backoff tuning.

## Notes
The alert uses node_netstat_Tcp_RetransSegs / node_netstat_Tcp_OutSegs.
