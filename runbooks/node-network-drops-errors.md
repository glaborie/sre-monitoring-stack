# Runbook: NodeNetworkDrops / NodeNetworkErrors

## Impact
The kernel or NIC is discarding packets on one interface. Symptoms range
from intermittent latency to outright connection failures for containers
using that interface.

## Triage
1. `ip -s -s link show <device>` - RX/TX errors vs drops.
2. Drops (not errors) -> usually saturation or buffer limits:
   - `ethtool -S <device> | grep -i drop`
   - ring buffer: `ethtool -g <device>`, increase RX/TX rings.
   - conntrack pressure also shows as drops -> node-conntrack-near-limit.md
3. Errors (CRC, carrier, collisions) -> hardware/driver: cabling, NIC,
   hypervisor vNIC, or a bridging problem after network changes.

## Resolution
- Drops: raise ring buffers / fix saturation / address conntrack.
- Errors: fix the physical layer or the hypervisor network backend.
- If the device is a docker bridge and this started after a restart, check
  iptables/ufw rules for DOCKER-USER chains that drop traffic.

## Notes
Alert query sums receive_*_drop_total + transmit_*_drop_total per device.
