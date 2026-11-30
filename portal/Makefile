# MAI-Home Housing Association Portal — the only entry point you need.
SHELL := /bin/bash
PY    := .venv/bin/python
ENV   := .env.portal
COMPOSE := docker compose -f docker-compose.portal.yml --env-file $(ENV)

.PHONY: help up down db-apply etl status places api web dev test invite-bootstrap invite-list audit-verify clean rails rails-bench

help:
	@echo "  make dev              start everything (db + api + web)"
	@echo "  make up               start the portal database"
	@echo "  make db-apply         apply schema + grants (idempotent)"
	@echo "  make etl              refresh aggregates from the source"
	@echo "  make status           refresh pipeline state"
	@echo "  make places           regenerate the map's postcode lookup"
	@echo "  make api / web        run one service"
	@echo "  make rails            run the guardrails service in the foreground"
	@echo "  make rails-bench      measure p50/p95 against the running one"
	@echo "  make test             full test suite (privacy gates included)"
	@echo "  make invite-bootstrap generate 10 one-time invite codes"
	@echo "  make invite-list      show code status (never plaintext)"
	@echo "  make audit-verify     check the audit hash chain"

up:
	$(COMPOSE) up -d
	@until [ "$$(docker inspect maihome-portal-db -f '{{.State.Health.Status}}')" = healthy ]; do sleep 1; done
	@echo "  portal db healthy on 127.0.0.1:55432"

down:
	$(COMPOSE) down

db-apply: up
	@set -a; . ./$(ENV); set +a; for f in 00_roles 10_portal_auth 20_portal_agg 40_portal_agg_tables 30_grants; do \
	  printf '  %-24s ' $$f; \
	  docker exec -i -e PGPASSWORD=$$PORTAL_DB_SUPERPASS maihome-portal-db \
	    psql -U $$PORTAL_DB_SUPERUSER -d $$PORTAL_DB_NAME -q -v ON_ERROR_STOP=1 \
	    -v db_name=$$PORTAL_DB_NAME -v portal_api_pass=$$PORTAL_API_PASS \
	    -v portal_loader_pass=$$PORTAL_LOADER_PASS -f /db/$$f.sql >/dev/null && echo OK || echo FAIL; \
	done

# $(ENV) is sourced, and that is load-bearing rather than tidiness.
# `packages.privacy.thresholds` reads PORTAL_DISCLOSURE_PROFILE from the
# ENVIRONMENT at import; cli.py reads $(ENV) with dotenv_values, which returns a
# dict and sets nothing. So a bare `python etl/…` in a fresh shell builds under
# `association` while the API — started the documented way, with $(ENV) sourced
# — serves under `research`. That combination publishes a cube suppressed harder
# than the controller asked for, and the API's startup guard does not catch it:
# it refuses a research cube under an association API, not the reverse. Cost one
# published build to find. The profile must be a property of the project, not of
# whichever shell happened to invoke make.
etl:
	@set -a; . ./$(ENV); set +a; $(PY) etl/maihome_etl/cli.py refresh --trigger manual

etl-force:
	@set -a; . ./$(ENV); set +a; $(PY) etl/maihome_etl/cli.py refresh --trigger manual --force

status:
	@set -a; . ./$(ENV); set +a; $(PY) etl/maihome_etl/cli.py status

# Regenerate the committed map lookup from the live build. `make etl` already
# does this whenever it publishes; this is for regenerating by hand.
# Suppression is applied HERE, under the profile this process runs as, so the
# sourced env matters for the same reason it matters above.
places:
	@set -a; . ./$(ENV); set +a; $(PY) etl/maihome_etl/cli.py places

api:
	@PYTHONPATH=apps/api:.:etl $(PY) -m uvicorn maihome_api.main:app --host 127.0.0.1 --port 8088 --reload

web:
	@cd apps/web && npm run dev

# Foreground, for development. In production this is a systemd user unit —
# `systemctl --user status maihome-rails`. No --reload: a reload rebuilds the
# embedding index, which is 2.4s of the 3.2s cold start.
#
# Same address and port as the unit, deliberately: there is one rails URL in
# this project, http://172.18.0.1:8099, and n8n has it hardcoded. A dev port
# that differs from the production port is how you end up benchmarking a
# process nothing is talking to. It does mean this target conflicts with the
# unit — `systemctl --user stop maihome-rails` first, and the bind error if you
# forget is the intended warning. 172.18.0.1 is the compose_default bridge
# gateway; see docs/RAILS_SERVICE.md § Reaching it from n8n.
rails:
	@PYTHONPATH=apps/rails:. FASTEMBED_CACHE_PATH=$(CURDIR)/var/fastembed \
	  $(PY) -m uvicorn maihome_rails.main:app --host 172.18.0.1 --port 8099

rails-bench:
	@$(PY) scripts/rails_bench.py

dev: db-apply etl
	@echo "  starting api on :8088 and web on :5173"
	@PYTHONPATH=apps/api:.:etl $(PY) -m uvicorn maihome_api.main:app --host 127.0.0.1 --port 8088 & \
	 cd apps/web && npm run dev

test:
	@$(PY) -m pytest tests/ -q

invite-bootstrap:
	@$(PY) scripts/invite_cli.py bootstrap

invite-list:
	@$(PY) scripts/invite_cli.py list

audit-verify:
	@$(PY) scripts/audit_verify.py

clean:
	$(COMPOSE) down -v
