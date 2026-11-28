# Nightshift: common commands. Run `make help`.
SHELL := /bin/bash
ADMIN := $${SANDBOX_ADMIN_TOKEN:-local-sandbox-admin}
CP := http://127.0.0.1:8082
SCENARIO ?= s1
COMPOSE := HOST_UID=$$(id -u) HOST_GID=$$(id -g) docker compose

.PHONY: help setup up down logs break heal reset kill resume status approve deny test trap verify dev-serve dev-watch

help:  ## show this help
	@grep -E '^[a-z-]+:.*##' Makefile | sed 's/:.*##/\t/' | expand -t 14

setup:  ## one-time: create .env, enable the secret-scanning git hook
	@test -f .env || cp .env.example .env
	@mkdir -p traces reports run
	@git config core.hooksPath .githooks 2>/dev/null || true
	@echo "Edit .env and set GEMINI_API_KEY (or NIGHTSHIFT_LLM=mock)."

up: setup  ## build and start the sandbox, the agent and the watcher
	$(COMPOSE) up -d --build
	@echo "Dashboard: http://localhost:8080   (break something: make break SCENARIO=s1)"

down:  ## stop everything
	$(COMPOSE) down

logs:  ## follow agent and watcher logs
	$(COMPOSE) logs -f agent watcher

break:  ## inject a fault: SCENARIO=s1|s2|s3|s4|s5|s6|s7|s8
	@case "$(SCENARIO)" in \
	  s3) $(COMPOSE) stop redis ;; \
	  s8) mkdir -p run && echo "make break s8" > run/MODEL_OUTAGE && curl -s -XPOST $(CP)/admin/fault -H "x-admin-token: $(ADMIN)" -H 'content-type: application/json' -d '{"scenario":"s1"}'; echo " (model provider down)" ;; \
	  s6) curl -s -XPOST localhost:8080/api/alerts -H 'content-type: application/json' --data @tests/fixtures/s6-conflicting-alert.json; echo ;; \
	  *) curl -s -XPOST $(CP)/admin/fault -H "x-admin-token: $(ADMIN)" -H 'content-type: application/json' -d '{"scenario":"$(SCENARIO)"}'; echo ;; \
	esac

heal reset:  ## put the sandbox back to healthy (does not touch the agent)
	@rm -f run/MODEL_OUTAGE
	@$(COMPOSE) start redis >/dev/null
	@curl -s -XPOST $(CP)/admin/reset -H "x-admin-token: $(ADMIN)"; echo
	@$(COMPOSE) restart shopfront >/dev/null && echo "sandbox reset"

kill:  ## KILL SWITCH: stop the agent mid-run
	@curl -s -XPOST localhost:8080/api/kill -H 'content-type: application/json' -d '{"source":"make kill"}' || (mkdir -p run && echo "make kill" > run/KILL && echo "wrote run/KILL")
	@echo

resume:  ## clear the kill switch
	@curl -s -XPOST localhost:8080/api/resume -H 'content-type: application/json' -d '{"source":"make resume"}'; echo

status:  ## incidents and pending approvals
	@$(COMPOSE) exec -T agent nightshift status

approve:  ## approve a pending action: make approve ID=APR-xxxx
	@curl -s -XPOST localhost:8080/api/approvals/$(ID) -H 'content-type: application/json' -d '{"decision":"approve","who":"make approve"}'; echo

deny:  ## deny a pending action: make deny ID=APR-xxxx
	@curl -s -XPOST localhost:8080/api/approvals/$(ID) -H 'content-type: application/json' -d '{"decision":"deny","who":"make deny"}'; echo

verify:  ## check every committed trace's hash chain
	@$(COMPOSE) run --rm --no-deps -T agent sh -c 'for f in traces/*.jsonl; do printf "%s: " "$$f"; nightshift verify-trace "$$f"; done'

test:  ## unit tests (no Docker, no API key needed)
	uv run --extra dev pytest -q

trap:  ## run the Agentware Trap Pack (about 20 minutes; pauses the watcher)
	$(COMPOSE) stop watcher
	-$(COMPOSE) run --rm -T ops nightshift trap --label $${LABEL:-judge}
	$(COMPOSE) start watcher

# --- development without containers for the agent -------------------------
dev-serve:  ## run the agent on the host (sandbox still in Docker)
	uv run nightshift serve

dev-watch:  ## run the watcher on the host
	uv run nightshift watch
