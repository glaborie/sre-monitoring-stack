# Extending the stack

## 1. Multi-host monitoring

The stack monitors its own host. For N hosts:

On each monitored host (agents only, no UIs):

```yaml
# agents.yml
services:
  node-exporter:
    image: prom/node-exporter:v1.12.1
    pid: "host"
    volumes: ["/:/rootfs:ro", "/proc:/host/proc:ro", "/sys:/host/sys:ro"]
    command: ["--path.procfs=/host/proc", "--path.sysfs=/host/sys", "--path.rootfs=/rootfs"]
    network_mode: host
  cadvisor:
    image: gcr.io/cadvisor/cadvisor:v0.55.1
    privileged: true
    devices: ["/dev/kmsg"]
    volumes: ["/:/rootfs:ro", "/var/run:/var/run:ro", "/sys:/sys:ro",
              "/var/lib/docker/:/var/lib/docker:ro", "/dev/disk/:/dev/disk:ro"]
    ports: ["8080:8080"]
  blackbox-exporter:        # optional: probes from that network's perspective
    image: prom/blackbox-exporter:v0.29.1
    cap_add: [NET_RAW]
    ports: ["9115:9115"]
```

In the central stack, scrape them by adding to `prometheus/prometheus.yml`:

```yaml
  - job_name: node-exporter
    static_configs:
      - targets: ["node-exporter:9100", "10.0.0.11:9100", "10.0.0.12:9100"]
        labels: {host: docker-host}
```

(or use `file_sd_configs` so hosts can be added without touching prometheus.yml).
The egress probes then exist per host: copy the `blackbox-icmp-egress` job
with each blackbox-exporter as the target address for independent egress truth.

## 2. Real paging: PagerDuty (ack + escalation chains)

Add to `alertmanager.yml` receivers:

```yaml
  - name: oncall-critical
    pagerduty_configs:
      - routing_key: '__PD_ROUTING_KEY__'
        severity: critical
        description: '{{ template "sre.title" . }}'
```

(`pagerduty_key_file` is supported if you mount the key as a secret.)
Add the token to `render.sh` + compose `environment`, keep the Slack channel
as the "eyes" and PagerDuty as the pager.

## 3. Grafana OnCall (open-source alternative to PagerDuty)

Deploy grafana/oncall next to the stack, point an Alertmanager webhook
receiver at its `/integrations/v1/alertmanager/<id>` endpoint and build
escalation chains (unacked after 10m -> secondary, 20m -> manager) in its UI.

## 4. OpenTelemetry path

The collector components are ready for OTel: Alloy can receive OTLP and the
demo apps already log JSON. To go full OTel:

1. add `otel-collector` (otel/opentelemetry-collector-contrib) with an
   `otlp` receiver + `prometheus`/`loki` exporters;
2. instrument services with OTel SDKs (or zero-code via Coroot/Beyla);
3. keep the SAME Prometheus rules - SLIs like `http_requests_total` follow
   OTel semantic conventions.

## 5. SLO rules at scale

Hand-written burn-rate rules scale to ~a dozen services. Beyond that, use
[Sloth](https://github.com/slok/sloth): you define one compact spec per
service and it generates exactly this recording/alert rule shape into
`prometheus/rules/`. The naming here (`slo:availability_error:ratio_rate5m`)
was chosen to be Sloth-compatible in spirit.

## 6. Tuning notification noise

- `group_interval` (5m) controls how often updates to an existing group are
  sent; `repeat_interval` controls reminders.
- Add silences for planned work: Alertmanager UI -> Silences.
- Route per team: add sub-routes matching `service=~"team-a-.*"` with their
  own receivers.
