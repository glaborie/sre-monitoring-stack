COMPOSE ?= docker compose

.PHONY: help up down restart ps logs reload dashboards test-alert test-warn smoke validate demo-on demo-off clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-16s\033[0m %s\n", $$1, $$2}'

up: dashboards ## Fetch community dashboards (if needed) and start the full stack
	$(COMPOSE) up -d --build

down: ## Stop the stack (keeps data volumes)
	$(COMPOSE) down

restart: ## Restart all services
	$(COMPOSE) restart

ps: ## Show service status
	$(COMPOSE) ps

logs: ## Tail logs of all services
	$(COMPOSE) logs -f --tail=50

dashboards: ## Download community dashboards from grafana.com into grafana/dashboards-community/
	./scripts/fetch-community-dashboards.sh

reload: ## Hot-reload Prometheus rules (POST /-/reload)
	curl -fsS -X POST http://127.0.0.1:9090/-/reload && echo "prometheus reloaded"

test-alert: ## Fire a test CRITICAL alert through Alertmanager -> Slack page webhook
	./scripts/test-alert.sh

test-warn: ## Fire a test WARNING alert through Alertmanager -> Slack warn webhook
	./scripts/test-alert.sh warning

smoke: ## Check every core endpoint answers
	./scripts/smoke.sh

validate: ## Validate local config files (YAML/JSON/Python) without Docker
	./scripts/validate.sh

demo-on: ## Restore demo probe targets (use with the demo overlay)
	cp prometheus/file_sd/demo-probes.json.demo prometheus/file_sd/demo-probes.json

demo-off: ## Empty demo probe targets (use when you remove the demo overlay)
	echo '[]' > prometheus/file_sd/demo-probes.json

clean: ## Stop the stack and delete all data volumes
	$(COMPOSE) down -v
