CONFIG ?= baseline
CONCURRENCY ?= 4
SPLIT ?= eval
REPEAT ?= 2
JUDGE_DIR ?= reports/judge
DC = docker compose
PY = $(DC) exec -T agent python
export CONFIG

.PHONY: up schema seed health test eval load down clean chat local
up:
	$(DC) build nimbus
	$(DC) up -d --wait db
	$(MAKE) schema
	$(DC) up -d --no-build --pull never nimbus agent agent2
	$(PY) -m tools.client ready
schema:
	@for f in nimbus_service/schema.sql agent/schema.sql agent/traces.sql; do \
		$(DC) exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"' < $$f || exit 1; \
	done
seed: schema
	$(PY) -m nimbus_service.seed
	$(PY) -m agent.rag
health:
	$(PY) -m tools.client health
test:
	$(PY) -m tools.validate_data
	$(PY) -m pytest -q -p no:cacheprovider tests
eval:
	$(PY) -m tools.runner --split $(SPLIT) --config $(CONFIG) --repeat $(REPEAT)
load:
	$(PY) -m tools.runner --split load --config $(CONFIG) --concurrency $(CONCURRENCY)
chat:
	$(DC) exec agent python -m tools.client
local:
	GIGACHAT_CA_BUNDLE_FILE=certs/ca_bundle.pem .venv/bin/python -m uvicorn agent.main:app --port 8000
down:
	$(DC) down
clean:
	$(DC) down -v

.PHONY: traces
traces:
	$(PY) -m tools.view $(ID)

.PHONY: faults gate regression judge judge-check judge-summary
faults:
	$(DC) exec -T -e EXPORT_FAULTS=1 agent python -m pytest -q -p no:cacheprovider tests/test_agent.py
regression: test
	$(PY) -m tools.runner --split regression --config $(CONFIG)
gate: test
	$(PY) -m tools.gate "$(BASE)" "$(CAND)" --judge-dir "$(JUDGE_DIR)"
judge-check:
	$(PY) -m tools.judge --baseline "$(BASE)" --candidate "$(CAND)" --out "$(JUDGE_DIR)" --dry-run
judge:
	$(PY) -m tools.judge --baseline "$(BASE)" --candidate "$(CAND)" --out "$(JUDGE_DIR)"
	$(MAKE) judge-summary
judge-summary:
	$(PY) -m tools.judge_summary "$(JUDGE_DIR)"

.PHONY: rollout
RUN ?= $(shell date +%s)
rollout: RUN_ID := $(RUN)
rollout:
	$(PY) -m tools.rollout start $(RUN_ID)
	CONFIG=candidate $(DC) up -d --no-deps --no-build agent
	$(PY) -m tools.client ready
	$(PY) -m tools.rollout switch $(RUN_ID)
	CONFIG=baseline $(DC) up -d --no-deps --no-build agent
	$(PY) -m tools.client ready
	$(PY) -m tools.rollout rollback $(RUN_ID)
