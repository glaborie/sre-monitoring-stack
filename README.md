# SRE Monitoring Stack for Docker

Production-grade, single-host monitoring that catches what Docker healthchecks
cannot see: **network degradation while containers still report `healthy`**.
Metrics, synthetic probes, logs, event capture, SLO burn-rate alerting and
Slack/email escalation - assembled from the standard open-source tools an SRE
already knows, wired the way the Google SRE workbook recommends.

```mermaid
flowchart LR
  subgraph containers["containers (yours + demo)"]
    api["demo-api"]
    dep["demo-dependency<br/>healthchecks lie on purpose"]
  end

  subgraph core["monitoring core"]
    prom["Prometheus"]
    am["Alertmanager"]
    graf["Grafana<br/>+ provisioned dashboards"]
    alloy["Alloy"]
    loki["Loki"]
  end

  subgraph host["host network"]
    ne["node-exporter<br/>retransmits, drops, conntrack"]
    cad["cAdvisor<br/>restarts, OOM"]
  end

  bb["blackbox-exporter"]
  ev["docker-events-exporter"]
  coroot["Coroot (eBPF)<br/>service map, DNS, retrans"]
  slack["Slack page / Slack warn / Email"]
  rb["runbooks/"]

  api -- "docker labels: scrape" --> prom
  bb -- "HTTP / ICMP / DNS probes" --> api
  dep -- "probed dependency path" --> bb
  bb --> prom
  ev -- "health/die/oom events" --> prom
  ne --> prom
  cad --> prom
  coroot --> prom
  prom -- "rules every 15s" --> am
  am -- "burn-rate + infra + probes" --> slack
  api -- "json-file logs" --> alloy
  dep -- "json-file logs" --> alloy
  ev --> alloy
  alloy --> loki
  loki --> graf
  prom --> graf
  graf --- rb
```

## The problem this solves

`HEALTHCHECK curl localhost:8888` proves the process works. It says nothing
about DNS, MTU, NAT, conntrack or routing - so a container can sit `healthy`
while every real request times out. This stack defends in depth:

| Layer | Signal | Implemented by |
|---|---|---|
| 1. Liveness | process works | your healthcheck (demo apps do it correctly: localhost only) |
| 2. Synthetic | dependency path works, from inside the network | blackbox-exporter: HTTP, ICMP, internal Docker DNS, egress DNS |
| 3. Host network | why it degrades | node-exporter: retransmits, drops, errors, conntrack; cAdvisor: restarts, OOM |
| 4. Events | state transitions, audit trail | docker-events-exporter: `health_status`, `die`, `oom`, restarts -> Prometheus metrics + Loki lines |
| 5. Deep visibility | per-connection truth, zero instrumentation | Coroot CE (eBPF): service map, DNS latency, retransmit causes |
| 6. User impact | is the SLO burning | RED metrics + multi-window burn-rate alerts (SRE workbook ch.5) |

## Quickstart

```bash
cp .env.example .env            # set Grafana password + Slack webhook (email optional)
openssl rand -hex 32            # paste into ARCANE_ENCRYPTION_KEY in .env
make up                         # fetches community dashboards, builds, starts everything
make smoke                      # every endpoint answers
make test-alert                 # fires a test CRITICAL alert -> Slack page webhook
make test-warn                  # fires a test WARNING alert -> Slack warn webhook
```

Open:

| URL | What |
|---|---|
| http://localhost:3000 | Grafana (`SRE - Network & Container Health` + Community dashboards) |
| https://portainer.localhost:8443 | Portainer - container/image/volume management |
| https://arcane.localhost:8443 | Arcane - second Docker manager UI |
| https://coroot.localhost:8443 | Coroot eBPF service map |
| http://localhost:9090 | Prometheus (rules/alerts UI) |
| http://localhost:9093 | Alertmanager |
| http://localhost:8882/api/data | demo-api business endpoint |
| http://localhost:8881/healthz | demo-dependency - stays green during blips |

The three management UIs sit behind Caddy: one HTTPS port, backends bound to
`127.0.0.1` only, and every request access-logged into Loki. Portainer and
Arcane authenticate with their own accounts - HTTP Basic auth cannot be put
in front of them, because browsers do not attach the cached Basic
credential to `fetch()`/XHR and their SPAs then break mid-session. Coroot
has no login of its own, so it is gated by **GitHub SSO** (oauth2-proxy):
create an OAuth App in GitHub with callback
`https://coroot.localhost:8443/oauth2/callback`, then set
`OAUTH2_PROXY_CLIENT_ID`, `OAUTH2_PROXY_CLIENT_SECRET` and
`GITHUB_ALLOWED_USERS` in `.env`. Until you do, nobody can log in
(fail-closed); `http://127.0.0.1:8888` still works via an SSH tunnel.
The certificate comes from Caddy's local CA - trust it once or accept the
browser warning:
`docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt .`

Portainer asks you to create the admin user on first open. Arcane generates
one: `docker compose cp arcane:/app/data/initial-admin-password .` (user
`arcane`). Both mount the Docker socket read-write and can do anything root
can - keep the proxy in front, and never publish 9443/3552 directly.

Requirements: Linux Docker host, ~4 GB RAM (Coroot's ClickHouse + second
Prometheus are the heavyweights), kernel >= 5.8 for eBPF, outbound internet
for the first image pull and the egress probes.

## The demo: watch "healthy but broken" get caught

`demo-dependency` simulates a network fault: every 90s, for 40s, it injects
1200 ms latency, 70% errors and black-holed connections - while `/healthz`
(and therefore Docker) stays green the whole time.

Expected timeline after `make up`:

| ~t | What you see |
|---|---|
| 1 min | probes for `demo-api`/`demo-dependency` appear green in Grafana |
| 2-3 min | first blip: p99 latency crosses 500 ms, probes fail intermittently, `SLODependencyProbeFastBurn` + `SLOAvailabilityFastBurn` fire to Slack/email |
| every 90s | `DemoDependencyNetworkBlip` (info) in Alertmanager UI, blip logs in the Grafana logs panel |
| any time | set `HEALTHZ_FAIL_AFTER_BLIPS=2` on demo-dependency to make it truly unhealthy -> `ContainerUnhealthy` fires from the real Docker event stream |

The demo generates its own load (3 rps), so burn rates move without you
touching anything.

Feel a blip by hand: `curl http://localhost:8881/upstream` during one -
1200 ms latency, 503s or a hang - while `curl http://localhost:8881/healthz`
stays green. That is the whole failure mode in two commands.

## Add YOUR containers

Opt in per container with labels - no central target list to maintain:
add this to the compose stack to monitor

```yaml
networks:
  sre-monitoring:
    external: true
    name: sre-monitoring

services:
  checkout:
    image: your-app
    labels:
      monitor.scrape: "true"     # scraped by Prometheus via docker_sd
      monitor.port: "8888"       # port serving /metrics
      monitor.service: "checkout" # logical name used by SLO rules + alerts
      monitor.env: "prod"
    logging:
      driver: json-file          # picked up by Alloy into Loki automatically
    networks: ["sre-monitoring"] # must be reachable by Prometheus      
```

Then:

1. every `http_requests_total` / histogram you expose in that service is
   sliced by `service="checkout"` automatically;
2. add blackbox probes for its dependency path (copy the
   `blackbox-demo-probes` job pattern or add targets to
   `prometheus/file_sd/demo-probes.json`);
3. add SLO recording + burn rules by copying the demo-api block in
   `prometheus/rules/00-slo-recording.yml` and
   `10-alerts-slo.yml` (change service selector + budget).

Healthchecks: keep them **liveness-only** (localhost). Network readiness
belongs in probes/metrics, never in a restart-triggering healthcheck.

## Alert tiers (what pages, what waits)

| Alert | Severity | Fires when |
|---|---|---|
| `SLOAvailabilityFastBurn` / `SLOLatencyFastBurn` / `SLODependencyProbeFastBurn` | critical | burn > 14.4x on 1h AND 5m |
| `SLOAvailabilitySlowBurn` / `SLOLatencySlowBurn` / `SLODependencyProbeSlowBurn` | warning | burn > 6x on 6h AND 30m |
| `SLOAvailabilityTicketBurn` | warning (tier=ticket) | burn > 3x on 1d AND 2h |
| `BlackboxProbeFailed` | critical | probe_success == 0 for 2m |
| `NodeConntrackNearLimit` | critical | conntrack > 90% of limit |
| `ContainerUnhealthy` / `ContainerOomKilled` | critical | docker event stream |
| `NodeHighTcpRetransmits` / `NodeNetworkDrops` / `NodeNetworkErrors` | warning | 2% / 10 pps / 5 errs |
| `ContainerRestartLoop` / `ContainerHealthFlapping` | warning | cAdvisor / events |
| `MonitoringComponentDown` | critical | any monitoring scrape failing 5m |
| `DemoDependencyNetworkBlip` | info (routed to /dev/null) | simulation active |
| `Watchdog` | none (routed to /dev/null) | always - heartbeat for an external dead-man switch |
| `AlertmanagerNotificationsFailing` | warning | Slack/webhook notification sends failing 10m |
| `DockerEventsExporterSilent` | warning | `docker-events` target gone from scrape config 15m |
| `CoreProbeTargetsMissing` | warning | core blackbox `probe_success` series absent 15m |
| `PrometheusRuleEvaluationFailures` | warning | rule group failed to evaluate in the last hour |

Every alert links a runbook in `runbooks/`; every critical alert repeats
hourly, warnings every 4h, grouped by alertname+service, with critical
inhibiting matching warnings during one incident.

## Notifications

- Slack: one `SLACK_WEBHOOK_URL_PAGE` and `SLACK_WEBHOOK_URL_WARN` webhook in
  `.env` (rendered into Alertmanager at startup - webhook URLs with `&` are
  escaped safely by `render.sh`). The channel is set when the webhook is
  created in Slack; the per-message `channel` field is ignored by Slack.
- Email: set `SMTP_*` in `.env` (empty `SMTP_HOST` disables email; Slack
  still works). Warnings go to `ALERT_EMAIL_WARN`, pages to `ALERT_EMAIL_PAGE`.
- Verify the whole path: `make test-alert` (critical -> page webhook) and
  `make test-warn` (warning -> warn webhook).
- Real paging (ack, escalation chains): add PagerDuty or Grafana OnCall -
  snippet in `docs/EXTENDING.md`.

## Repository map

```
docker-compose.yml            core: prometheus, alertmanager, grafana, loki,
                              alloy, node-exporter, cadvisor, blackbox,
                              docker-events-exporter, portainer, arcane
docker-compose.coroot.yml     eBPF layer (adapted verbatim from upstream)
docker-compose.demo.yml       demo api + flaky dependency
docker-compose.proxy.yml      TLS front door (Caddy) + GitHub SSO for Coroot
prometheus/prometheus.yml     scrape config incl. docker_sd label discovery
prometheus/rules/             recording + alerting rules (6 files)
prometheus/alertmanager/      routing, templates, .env renderer
prometheus/blackbox/          probe modules
prometheus/file_sd/           demo probe targets (make demo-off to clear)
loki/, alloy/                 log pipeline
proxy/                        Caddyfile: TLS for the UIs, forward_auth for Coroot
grafana/provisioning/         datasources + dashboards (auto-provisioned)
grafana/dashboards/           custom SRE dashboard (scripts/gen_dashboard.py)
events-exporter/              docker events -> metrics + Loki (stdlib python)
demo/                         demo apps (read their docstrings)
runbooks/                     one runbook per alert
scripts/                      gen_dashboard, fetch-community-dashboards,
                              test-alert, test-warn, smoke, validate
docs/EXTENDING.md             multi-host, PagerDuty, OTel, Sloth
docs/SECURITY.md              exposure map, scan results, accepted risks
```

## Validation without Docker

```bash
make validate    # YAML/JSON/Python checks + alert->runbook cross-check
```

With Docker: `docker compose config` (merged view), then `make up && make smoke`.

## Troubleshooting

- **alertmanager restarts**: `docker logs alertmanager` - usually empty
  SMTP fields. `SMTP_HOST=` empty + filled `ALERT_EMAIL_*` is fine; filled
  SMTP_HOST + wrong credentials fails only at send time.
- **no egress alerts but no internet on the host**: expected - the egress
  probes (ICMP/DNS to 1.1.1.1) will fire; remove those jobs from
  prometheus.yml in an air-gapped deployment.
- **coroot node-agent exits**: kernel lacks eBPF (need >= 5.8, or run
  without `docker-compose.coroot.yml` via COMPOSE_FILE).
- **node-agent: `neither debugfs nor tracefs are mounted`**: mount tracefs on
  the host (`mount -t tracefs tracefs /sys/kernel/tracing`). On Docker
  Desktop/WSL the container gets an empty sysfs instead, so mount it on the
  shared path and point `TRACEFS_PATH` at it in `.env`:
  `sudo mkdir -p /mnt/wsl/tracefs && sudo mount -t tracefs tracefs /mnt/wsl/tracefs`
  (add it to `/etc/fstab` to survive reboots), then `docker compose up -d --force-recreate node-agent`.
- **coroot says "No metrics found, install node-agent"** (Docker Desktop/WSL):
  the agent reads the node identity from `/proc/1/root/etc/machine-id`, which
  in the Docker Desktop VM is a dangling symlink to `/var/lib/machine-id`
  (and absolute symlinks resolve in the agent's own root, not the VM's). Give
  the VM a real file, then recreate the agent:
  `docker run --rm --privileged --pid=host alpine sh -c 'rm -f /proc/1/root/etc/machine-id && cat /proc/sys/kernel/random/uuid | tr -d - > /proc/1/root/etc/machine-id'`
  Coroot drops `node_info` without `machine_id`/`system_uuid`, which is what
  triggers that banner. Not needed on native Linux.
- **coroot has no data / `failed to discover ClickHouse cluster info`**: the
  address is persisted per project in Coroot's `db.sqlite` after first
  bootstrap; `--bootstrap-clickhouse-address` alone will not change it.
  Update Settings -> project -> ClickHouse to `clickhouse:9000`.
- **demo alerts never fire**: check `docker compose ps`, then Prometheus
  http://localhost:9090/targets - demo containers must be `up` in the
  docker-containers job (labels correct?) and in blackbox-demo-probes
  (file_sd not emptied?).

## Standards & upstream credits

Built to follow existing standards rather than invent new ones:

- Alerting on SLOs: Google SRE Workbook, ch. 5 (multi-window multi-burn-rate)
  - https://sre.google/workbook/alerting-on-slos
- USE method for network resources: Brendan Gregg
- OpenTelemetry-compatible structured logging (JSON lines with level/ids)
- Grafana Alloy: successor of Promtail - https://grafana.com/docs/alloy/latest/
- Coroot CE compose: adapted verbatim from
  https://github.com/coroot/coroot (deploy/docker-compose.yaml)
- node/cadvisor monitoring pattern: stefanprodan/dockprom
- Community dashboards: 1860 (Node Exporter Full), 10566 (Docker & OS metrics via cAdvisor),
  13646 (Blackbox), 13407 (Loki), 9578 (Alertmanager)
- To industrialize SLO rule authoring at scale, point teams at
  https://github.com/slok/sloth (generates the same burn-rate shape)

