# Runbook: ContainerUnhealthy / ContainerHealthFlapping

## Impact
Docker marked the container unhealthy (or it flaps). Remember: this signal
means the HEALTHCHECK command failed - not necessarily that users are hurt,
and NOT proof that the network works. The reverse is equally true: a healthy
status proves nothing about egress.

## Triage
1. Which check failed? Find the healthcheck in the compose file / Dockerfile:
   `docker inspect <container> --format '{{json .Config.Healthcheck}}'`
2. Reproduce it manually:
   `docker exec <container> <healthcheck command>` and read the error.
3. Events timeline: Grafana logs panel, query {job="docker-events"} - shows
   every health_status transition with timestamps.
4. Logs: {container="<name>"} around the transition time.
5. If the check hits a dependency: the dependency probe dashboard decides
   whether this is a network event or an app event.

## Resolution
- Flapping: usually a healthcheck too tight for the dependency's normal
  latency, or an intermittent dependency. Widen timeout/retries ONLY if the
  app is actually fine (check SLO burn first).
- Persistent unhealthy: fix the app or dependency; if Docker restart policy
  is triggered, watch for restart storms (see container-restart-loop.md).

## Notes
This alert is sourced from the Docker EVENT stream (docker-events-exporter),
so it works even for containers without a static exporter.
