# Runbook: ContainerRestartLoop

## Impact
A container restarted >3 times within 15 minutes. During each restart the
service is unavailable; pools warm up from cold; other services see
connection errors that look like network issues.

## Triage
1. `docker compose ps` + `docker inspect <container> --format '{{.State.ExitCode}} {{.State.Error}}'`
2. Logs from the PREVIOUS run: `docker compose logs <service> --previous 2>/dev/null || docker logs <container> | tail -100`
3. OOM? -> container-oom-killed.md (check cAdvisor oom counters first)
4. Crash on startup (bad config/env)? The logs usually show it.
5. Crash-looping because a DEPENDENCY is down? Check probe + SLO panels:
   if the dependency probe fails too, fix the dependency first - do not
   restart everything.

## Resolution
Fix root cause (config, OOM, dependency). If restart is your own
restart-policy, add backoff (restart: unless-stopped already backs off in
Compose v2). Only after root cause: `docker compose up -d <service>`.

## Notes
Signal: changes(container_start_time_seconds[15m]) > 3 from cAdvisor.
