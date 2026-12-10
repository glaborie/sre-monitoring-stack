# Security posture

Single-host monitoring stack. This file records what is exposed, what is
trusted, what was scanned, and what is knowingly accepted - so the next
review starts from facts instead of re-discovery.

Last review: **2026-11-20**. Next review: **2027-02-20** (quarterly, or on
any new image/service).

## 1. Scope and assumptions

- One Docker host, one trust domain. No multi-tenancy, no internet-facing
  ingress in the default configuration.
- The monitoring plane is **not** hardened for public exposure. Anything
  published on `0.0.0.0` is expected to sit behind a firewall or a TLS
  reverse proxy with its own authentication.
- Containers that mount `/var/run/docker.sock` are root-equivalent on the
  host. That is a trust boundary, not a bug; it is listed per service below.
- Docker Desktop / WSL2 is not a supported production target: eBPF is
  restricted (see §8) and nested kernel mounts do not propagate.

## 2. Exposure map

Published on all interfaces (`0.0.0.0`) - these are the ones that matter:

| Port | Service | Auth | Transport |
|---|---|---|---|
| 3000 | Grafana | local users, sign-up disabled | HTTP |
| 8443 | Caddy (fronts Portainer, Arcane, Coroot) | per-app login for all three, plus GitHub SSO for Coroot | HTTPS, Caddy local CA |

Bound to `127.0.0.1` only: Portainer 9443, Arcane 3552, Coroot 8888,
Prometheus 9090, Alertmanager 9093, Loki 3100, Alloy 12345, node-exporter
9100, cAdvisor 8081, blackbox 9115, docker-events-exporter 9134, Coroot
Prometheus 9091, ClickHouse 9900, demo apps 8881/8882.

Verify with `docker compose ps --format '{{.Name}} {{.Ports}}'`.
The management UIs are reachable only through the proxy
(`https://portainer.localhost:8443`, `arcane.`, `coroot.`) unless the proxy
overlay is removed from `COMPOSE_FILE`.

## 3. Privileged components

| Service | Host access | Consequence if compromised |
|---|---|---|
| Portainer | `docker.sock` **rw** | full host root |
| Arcane | `docker.sock` **rw** | full host root |
| Prometheus | `docker.sock` **ro**, admin API enabled | read all container metadata; reload config |
| Alloy | `docker.sock` **ro** | read container logs of every service |
| docker-events-exporter | `docker.sock` **ro** | read container lifecycle metadata |
| node-agent (Coroot) | `privileged`, `pid: host`, tracefs | host-wide syscall visibility |
| cAdvisor | `privileged`, `/dev/kmsg` | host metrics + kernel log |

Any compromise of the two management UIs (Portainer, Arcane) is a full host
compromise. They are the highest-value targets in this stack.

## 4. Authentication state

| Service | Authentication | Notes |
|---|---|---|
| Grafana | yes, local | `GF_USERS_ALLOW_SIGN_UP=false`, admin from `.env` |
| Portainer | yes | admin claimed; only reachable through the proxy |
| Arcane | yes | password reset via `ARCANE_ALLOW_CLI_PASSWORD_RESET`; only through the proxy |
| Caddy (proxy) | TLS + access log | authenticates nothing for Portainer/Arcane (their own login is the gate); Coroot is gated by GitHub SSO |
| Alertmanager | **none** | anyone reaching 9093 can create silences and suppress alerts; localhost-only |
| Prometheus | **none** | `--web.enable-admin-api`; localhost-only |
| Loki | **none** | localhost-only |
| Coroot | yes (admin password, own users since 1.29) | plus GitHub SSO at the proxy; localhost bind remains |
| ClickHouse | default user, no password | exposed on `127.0.0.1:9900`; Coroot-only |

The proxy adds TLS and records access; it is not an identity system.
HTTP Basic cannot be placed in front of Portainer/Arcane: browsers do not
attach the cached Basic credential to `fetch()`/XHR, so the SPA loads and
then every `/api/*` call returns 401 (observed 2026-11-20 - authenticated
`/` returns 200 while `/api/auth/bootstrap` returns 401 without an
`Authorization` header). For per-user SSO use a cookie-based front end
(Authelia, oauth2-proxy), which does work with SPAs.

## 5. Secrets

- `.env` is **not tracked** in git (`.gitignore`); `.env.example` holds
  placeholders only. Verify: `git ls-files .env` must print nothing.
- History caveat: commits before `78238bd` still contain an old Slack
  webhook URL. It was rotated 2026-11-20; the repository history still
  contains the dead value. Rewrite history if the repo is ever shared.
- Secrets in use: Grafana admin password, Slack webhooks (page/warn), SMTP
  credentials, `ARCANE_ENCRYPTION_KEY`, `OAUTH2_PROXY_CLIENT_SECRET`,
  `OAUTH2_PROXY_COOKIE_SECRET`.
- `ARCANE_ENCRYPTION_KEY` encrypts Arcane's stored secrets. Rotating it
  without a migration makes those secrets unreadable - treat rotation as a
  data-loss operation, not a routine one.
- Nothing sensitive is baked into images or compose files; values arrive
  through environment interpolation with `:-` defaults.

## 6. Supply chain and image policy

- Every image is pinned to an explicit tag. No `:latest` in any compose file.
  Coroot images are versioned independently (1.29.4 / 1.38.3 / 1.12.0).
- Locally built images (`sre-*:local`) start from `python:3.12-alpine` and
  run `apk upgrade --no-cache`, because the upstream tag lagged a krb5
  security fix.
- Known gap: tags are pinned, **digests are not**. An upstream retag would
  silently change what runs. Pin digests if reproducibility becomes a
  compliance requirement.
- Scanning: Trivy 0.76.2, fixable `CRITICAL`/`HIGH` only. Arcane runs its
  own Trivy scanner for the same images.

Reproduce the table below:

```bash
docker image ls --format '{{.Repository}}:{{.Tag}}' | grep -v '<none>' | sort -u | while read i; do
  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock \
    -v trivy-cache:/root/.cache/trivy aquasec/trivy:0.76.2 image \
    --quiet --image-src docker --scanners vuln --severity CRITICAL,HIGH \
    --ignore-unfixed --format table "$i"
done
```

## 7. Scan results and accepted risks

Fixable `CRITICAL`/`HIGH` as of 2026-11-20. Unfixable findings are excluded
by policy - they are not actionable and tracking them produces noise.

| Image | CRIT | HIGH | Disposition |
|---|---|---|---|
| `cadvisor:v0.55.1` | 4 | 82 | **accepted** - latest upstream; no newer image exists. Reachable from localhost only. Recheck on each upstream release. |
| `grafana:13.2.6` | 0 | 19 | **accepted** - Go stdlib/`x/net` inside Grafana's own binaries and bundled plugins; upstream rebuild required. |
| `coroot-node-agent:1.38.3` | 0 | 18 | **accepted** - Go stdlib; upstream. Privileged but not network-exposed. |
| `coroot-cluster-agent:1.12.0` | 0 | 18 | **accepted** - same. |
| `coroot:1.29.4` | 0 | 9 | **accepted** - same; UI gated by the proxy (see §4). |
| `portainer:2.45.4` | 0 | 7 | **accepted** - latest upstream, Go stdlib. |
| `prometheus:v3.16.0` | 0 | 2 | **accepted** - latest upstream. |
| `alertmanager:v0.35.0` | 0 | 2 | **accepted** - latest upstream. |
| `blackbox-exporter:v0.29.1` | 0 | 1 | **accepted** - latest upstream. |
| `clickhouse-server:24.3` | ? | ? | **unknown, not clean** - Trivy only inspects the Ubuntu layer, not the static ClickHouse binary. Upgrade path tracked separately. |
| everything else | 0 | 0 | `loki 3.6.22`, `node-exporter 1.13.1`, `alloy 1.22.0`, `arcane 3.1.1`, coroot prometheus `v3.16.0`, the three `sre-*:local` images |

Resolved in this review: Loki 1 critical + 50 high, Coroot's Prometheus 4
critical + 100 high, 3 x 16 high in the python base images, node-exporter 16
high. Grafana, node-exporter and Loki were also taken to current releases.

## 8. Known gaps

1. Only Coroot has an SSO gate in front of it; Portainer and Arcane rely on
   their own accounts. Extending SSO to them means OIDC in each app, not
   proxy Basic auth (which breaks single-page apps). GitHub is not an org
   IdP here: access is an allowlist of logins/orgs, so revoking a person
   means editing `GITHUB_ALLOWED_USERS` and restarting the proxy.
2. No digest pinning (§6).
3. ClickHouse 24.3 is behind current releases and cannot be scanned (§7).
   Any upgrade needs a data backup and a Coroot compatibility check.
4. Alertmanager, Prometheus, Loki and Coroot have no authentication of their
   own. Acceptable only while bound to `127.0.0.1`; re-evaluate before any
   proxy exposure.
5. Docker `exec` events are not captured by the events exporter - the audit
   trail covers lifecycle (start/stop/die/oom/health), not interactive access.
6. eBPF under Docker Desktop/WSL2 needs tracefs on a shared mount
   (`TRACEFS_PATH`, see README troubleshooting). Without it the node-agent
   cannot link its programs.
7. Secrets in `.env` (proxy hash, Arcane key, webhooks) have no rotation
   automation; see §5 for what rotation costs.

## 9. Detection and review

- `MonitoringComponentDown` pages when a monitoring component stops being
  scraped; `Watchdog` is the always-firing heartbeat for an external
  dead-man switch.
- `DockerEventsExporterSilent`, `CoreProbeTargetsMissing` and
  `AlertmanagerNotificationsFailing` catch the case where an alert can no
  longer fire at all (see `runbooks/alerting-pipeline-broken.md`).
- Quarterly: rerun the scan in §6, update §7 and the review dates here.
- On any new service: add it to §2 and §3 before exposing a port.
