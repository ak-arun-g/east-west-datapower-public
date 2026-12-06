# ==============================================================================
# DataPower API Telemetry - developer and test entry point
#
#   make up                 start the lab (async mode) and wait until ready
#   make test               functional + resilience suites in the current mode
#   make test-all           full matrix: async and file mode, incl. performance
#   make down / clean       stop the lab / remove everything generated
#
# Variables: MODE=async|file  STORE=file|dist  (see `make help`)
# SPDX-License-Identifier: Apache-2.0
# ==============================================================================
SHELL        := /usr/bin/env bash
.SHELLFLAGS  := -euo pipefail -c
.DEFAULT_GOAL := help

MODE    ?= async
STORE   ?= file
VERSION := $(shell cat VERSION)
COMPOSE := docker compose -f lab/docker-compose.yml
PY      := python3 -I -B
RUN     := lab/.run

export MODE STORE

.PHONY: help
help: ## Show this help
	@printf 'DataPower API Telemetry %s\n\nUsage: make <target> [MODE=async|file] [STORE=file|dist]\n\n' "$(VERSION)"
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "} {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'
	@printf '\nCurrent lab: %s\n' "$$(cat $(RUN)/rendered 2>/dev/null | tr '\n' ' ' || true)"

# ---------------------------------------------------------------- prerequisites
.PHONY: check-tools
check-tools: ## Verify required local tools
	@for t in docker openssl python3 curl; do command -v $$t >/dev/null || { echo "missing tool: $$t" >&2; exit 1; }; done
	@docker compose version >/dev/null || { echo "docker compose v2 is required" >&2; exit 1; }
	@echo "tools OK"

.PHONY: certs
certs: ## Generate lab CA, mTLS certs, CE token and DataPower admin user (lab/.run)
	@lab/scripts/gen-secrets.sh

# ---------------------------------------------------------------- lab lifecycle
.PHONY: render
render: ## Render lab DataPower config for MODE/STORE into lab/.run
	@lab/scripts/render.sh

.PHONY: up
up: check-tools certs render ## Start the lab in MODE (default async) and wait until telemetry flows
	@$(COMPOSE) up -d --remove-orphans echo-backend ce-standin fault-sink fluent-bit
	@$(COMPOSE) up -d --force-recreate datapower
	@lab/scripts/wait-ready.sh
	@echo "lab is up: MODE=$(MODE) STORE=$(STORE) | WebGUI https://localhost:19090 (admin / see $(RUN)/webgui-password)"

.PHONY: down
down: ## Stop the lab (keeps generated certs and config)
	@$(COMPOSE) down --remove-orphans

.PHONY: config
config: ## Re-render telemetry-config.json only (applies live within ~3 s, no restart)
	@lab/scripts/render.sh --config-only
	@sleep 7; echo "applied"

.PHONY: status
status: ## Show containers, telemetry gate state and CE stand-in counters
	@$(COMPOSE) ps
	@echo; echo "Fluent Bit health: $$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$${LAB_PORT_FLB:-12020}/api/v1/health)"
	@echo "Health gate transitions (latest):"; grep -h 'F5_TELEMETRY_HEALTH' $(RUN)/logs/*.log 2>/dev/null | tail -3 || true
	@echo "CE stand-in: $$(curl -s http://127.0.0.1:$${LAB_PORT_CE:-18091}/stats)"

.PHONY: logs
logs: ## Follow logs of all lab containers
	@$(COMPOSE) logs -f --tail 50

# ---------------------------------------------------------------- tests
.PHONY: test
test: test-functional test-wsp test-resilience ## Functional (MPGW + WSP) + resilience suites against the running lab

.PHONY: test-functional
test-functional: ## MPGW: capture correctness, CE schema, masking, transparency
	@$(PY) tests/functional/test_capture.py
	@$(PY) tests/functional/test_transparency.py

.PHONY: test-wsp
test-wsp: ## Web Service Proxy: SOAP 1.1/1.2 capture, transparency, WSDL validation, faults
	@$(PY) tests/functional/test_wsp.py

.PHONY: test-resilience
test-resilience: ## Receiver faults, health gate, outage and recovery
	@$(PY) tests/resilience/test_fault_matrix.py
	@$(PY) tests/resilience/test_health_gate.py

.PHONY: test-perf
test-perf: ## Throughput/latency overhead vs control gateway, CPU/memory, delivery
	@$(PY) tests/performance/test_overhead.py

.PHONY: test-all
test-all: ## Full matrix: async then file mode, all suites; writes tests/results/
	@rm -rf tests/results; mkdir -p tests/results
	@for m in async file; do \
	  echo; echo "################ MODE=$$m ################"; \
	  $(MAKE) --no-print-directory up MODE=$$m; \
	  rc=0; $(MAKE) --no-print-directory test test-perf MODE=$$m || rc=$$?; \
	  mkdir -p tests/results/$$m; mv tests/results/*.json tests/results/$$m/ 2>/dev/null || true; \
	  [ $$rc -eq 0 ] || { echo "MODE=$$m: test failures (see tests/results/$$m)"; exit $$rc; }; \
	done
	@$(PY) tests/lib/report.py tests/results

# ---------------------------------------------------------------- quality
.PHONY: lint
lint: ## Syntax-check GatewayScript, Python, shell; validate JSON
	@for f in src/datapower/gatewayscript/*.js lab/*/server.js; do \
	  docker run --rm -v "$$PWD/$$f:/f.js:ro" node:20-alpine node --check /f.js || exit 1; done
	@$(PY) -c 'import sys; [compile(open(f).read(), f, "exec") for f in sys.argv[1:]]' tests/*/*.py
	@for f in lab/scripts/*.sh; do bash -n "$$f"; done
	@$(PY) -m json.tool src/datapower/config/telemetry-config.example.json >/dev/null
	@echo "lint OK"

.PHONY: scan-secrets
scan-secrets: ## Fail if private keys, certificates or known secrets are in tracked sources
	@hits=$$(grep -rIlE --exclude-dir=.git --exclude-dir=.run --exclude-dir=results --exclude-dir=dist --exclude=Makefile \
	    -e '-----BEGIN ([A-Z ]*PRIVATE KEY|CERTIFICATE)-----' \
	    -e 'password-hashed "\$$[0-9a-z]+\$$' \
	    -e 'x-volterra-apisec-auth-token[: ]+[A-Za-z0-9]{16,}' . || true); \
	 bad=$$(find . \( -path ./.git -o -path ./lab/.run -o -path ./dist \) -prune -o -type f \
	    \( -name '*.pem' -o -name '*.key' -o -name '*.crt' -o -name '*.p12' -o -name '*.pfx' -o -name '*.jks' -o -name '.env' -o -name 'auto-user.cfg' \) -print); \
	 if [ -n "$$hits$$bad" ]; then printf 'secret material found:\n%s\n%s\n' "$$hits" "$$bad" >&2; exit 1; fi
	@echo "no secret material found"

# ---------------------------------------------------------------- release
.PHONY: package
package: lint scan-secrets ## Build dist/datapower-api-telemetry-<version>.tar.gz (customer bundle)
	@rm -rf dist; mkdir -p dist/datapower-api-telemetry-$(VERSION)
	@cp -R src docs README.md RELEASE.md CHANGELOG.md SECURITY.md LICENSE VERSION dist/datapower-api-telemetry-$(VERSION)/
	@tar -C dist -czf dist/datapower-api-telemetry-$(VERSION).tar.gz datapower-api-telemetry-$(VERSION)
	@(cd dist && shasum -a 256 datapower-api-telemetry-$(VERSION).tar.gz > datapower-api-telemetry-$(VERSION).tar.gz.sha256)
	@rm -rf dist/datapower-api-telemetry-$(VERSION)
	@ls -1 dist/

.PHONY: clean
clean: ## Stop the lab and delete generated certs, config, logs, results, dist
	@$(COMPOSE) down -v --remove-orphans 2>/dev/null || true
	@rm -rf $(RUN) tests/results dist
	@find . -name __pycache__ -prune -exec rm -rf {} +
	@echo "clean"
