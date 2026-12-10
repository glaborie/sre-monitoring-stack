# Runbook: NodeFilesystemAlmostFull / NodeFilesystemFull

## Impact
Prometheus TSDB, Loki chunks and Docker itself need disk. Below 10% free you
should act today; below 2% expect write failures, data loss and cascading
service failures within hours.

## Triage
1. `df -h` - identify the mountpoint from the alert label.
2. If it is the docker root:
   - `docker system df` then `docker system prune` (careful in prod)
   - `du -sh /var/lib/docker/*` (usually overlay2/containers logs)
3. Monitoring data (this stack):
   - Prometheus: 30d retention at 15s scrape - lower via
     `--storage.tsdb.retention.time` if disk is small.
   - Loki: 30d retention - lower `retention_period` in loki/loki.yml.
   - container logs are capped (50MB x 5 files) in docker-compose.yml.

## Resolution
Free space, then verify the trend reversed on the dashboard. Add disk or
move /var/lib/docker to a larger volume. Set a growth budget per component.

## Notes
AlmostFull is a 30m warning; Full is critical with 15m hold.
