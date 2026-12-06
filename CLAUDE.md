# CLAUDE.md

@AGENTS.md
@SOUL.md
@PLAN.md

Assignment spec: `docs/Assignment_4_Description.pdf` (13 pages, read it with the `pages` parameter). Course map template: `docs/Capability-to-Code-Map_course_sample.md`.

## How to work

- One phase of `PLAN.md` at a time, starting at C0. Stop after each phase and report what you verified on the deployed service.
- Run `make check` before every commit. Small commits, plain messages.
- Run `python scripts/capmap.py` after touching code with `CAPMAP` markers.
- Never write content in `PROCESS_LOG.md`. Log raw facts in `docs/DEV_NOTES.md`.
- Never print, log or commit secrets.

## Commands (fill in as they land, keep them accurate)

```
install:   uv venv --python 3.12 .venv && make install      (installs requirements-dev.txt -> requirements.lock)
run:       make run                                           (uvicorn scout.web.app:app --reload)
test:      make check                                         (ruff, mypy strict, pytest; DB tests skip without a DB)
db tests:  SCOUT_TEST_NEON=1 .venv/bin/python -m pytest -m db (separate scout_test database; setup: scripts/setup_test_db.py)
migrate:   .venv/bin/python scripts/migrate.py                (writer role; also creates checkpoint tables)
secrets:   .venv/bin/python scripts/push_secrets.py [NAME]    (.env -> Secret Manager)
deploy:    GCP_PROJECT=assignment-4-516718 ./deploy/deploy.sh
smoke:     .venv/bin/python scripts/smoke_deployed.py --url $SCOUT_URL [--run "Corning|Who relies on Corning?"]
llm smoke: .venv/bin/python scripts/llm_smoke.py --n 5
evals:     .venv/bin/python -m evals.harness --suite quality --mode agent --runs 3   (and --mode single_shot; --suite cost --from <file>)
memory:    .venv/bin/python -m evals.memory_suite
ops:       .venv/bin/python scripts/ops_report.py --since <UTC>
attacks:   SCOUT_ENV=local SCOUT_FIXTURES=on .venv/bin/python -m evals.adversarial.run_attacks
demo:      .venv/bin/python scripts/demo_check.py --url $SCOUT_URL --runs <ids>
capmap:    .venv/bin/python scripts/capmap.py [--check]
```
Deployed: https://exposure-scout-506810350998.us-west1.run.app (project assignment-4-516718, us-west1).
