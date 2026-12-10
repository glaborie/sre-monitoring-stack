# Runbook: ContainerOomKilled

## Impact
The kernel killed a process inside the container. Symptoms afterwards often
look like network failures: dead connection pools, TLS renegotiations,
upstream timeouts - while /healthz (if it survived) stays green.

## Triage
1. Confirm: `docker inspect <container> --format '{{.State.OOMKilled}} {{.State.ExitCode}}'`
2. Memory profile: cAdvisor dashboard (Community folder) -> container memory
   vs limit; or `docker stats --no-stream <container>`.
3. Leak or burst? Slow growth over hours = leak; sudden spike = load or
   misconfiguration (unbounded cache, huge payload, OOM from a single file).
4. Check for other victims: kernel log `dmesg -T | grep -i oom`.

## Resolution
- Raise the memory limit if it was simply too small
  (compose: `deploy.resources.limits.memory` / `mem_limit`).
- Fix the leak (heap profile) or bound the cache / streaming buffer.
- Add a hard p99 memory alert before it happens again
  (container_memory_working_set_bytes vs container_spec_memory_limit_bytes).

## Notes
OOM kills are a classic false "network issue" source: the TCP stack of the
dying process resets sockets, upstreams log connection errors, healthcheck
may still pass for a moment.
