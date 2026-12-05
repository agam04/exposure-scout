# DEV_NOTES.md

Raw log, appended by Claude Code after each phase. Facts only. Agam turns this into PROCESS_LOG.md.

## Phase log
<!-- For each phase: date, what changed, what was verified on the deployed service and how, bugs and fixes, mostly AI-written files -->

### C0 scaffold (2026-12-03 to 2026-12-04, done)
- Changed: package layout (scout/{edgar,agent,memory,guardrails,web}), exact pins (requirements*.txt), pyproject (ruff, mypy strict, pytest), Makefile, settings with SecretStr, JSON logging for Cloud Logging, UTC/display-tz helpers, /health + index page, plain-SQL migration runner, Neon role SQL, non-root Dockerfile, Cloud Build + Cloud Run deploy script, GCP setup script, GitHub Actions CI with a Postgres 17 service.
- Verified locally: `make check` = ruff clean, mypy strict clean, 11 passed, 1 skipped (test_db needs TEST_DATABASE_URL; runs in CI).
- Timezone tests: near-midnight UTC (shows previous day in LA), PDT in summer, DST switch on 2026-11-01, naive datetimes refused.
- Config refuses SCOUT_GUARDRAILS=off and SCOUT_FIXTURES=on unless SCOUT_ENV=local (tested).
- GCP project: assignment-4-516718 (Agam created it, 2026-12-04). setup_gcp.sh enabled APIs, created Artifact Registry repo `scout`, runtime SA `scout-run` (secretAccessor only), build SA `scout-build` (objectViewer, artifactregistry.writer, logWriter).
- Deployed: https://exposure-scout-506810350998.us-west1.run.app, revision on commit 5bfe2d7. Checked with curl 2026-12-04 18:52 UTC: `/` 200 (shows "2026-12-04 10:52 PST", correct for 18:52 UTC), `/static/app.css` 200, `/health` 200 `{"status":"ok","sha":"5bfe2d7"}`. No WARNING+ log entries on that revision.
- Neon (2026-12-04): Agam created project exposure-scout, AWS us-west-2, Postgres 18.7 (Neon default, not 17; CI moved to postgres:18 to match). scripts/setup_neon.py created database `scout`, roles scout_writer and scout_agent_ro with generated passwords (written to .env only), grants, and default privileges set by scout_writer so its tables are readable by the agent role. scripts/migrate.py applied 0001_init.sql.
- Verified on Neon: scout_agent_ro can SELECT app_meta; INSERT and CREATE TABLE both raise InsufficientPrivilege; scout_writer can UPDATE. tests/test_db.py passed against Neon (1 passed).
- Secret Manager: DATABASE_URL_AGENT_RO, DATABASE_URL_WRITER, SCOUT_ADMIN_TOKEN, SEC_USER_AGENT. Cloud Run service shows all four as secret refs, not plain env.
- Deployed b0384a2: `/ready` returns `{"db":"ok","schema":"c0"}` 200 (read-only role through Secret Manager), `/` 200, `/health` 200.
- CI: private repo github.com/agam04/exposure-scout. Run 47455885327 on main: ruff clean, mypy clean (14 files), 13 passed, 0 skipped (test_db ran against the postgres:18 service container).
- C0 done criteria met: deployed URL serves the page, /health green, make check passes in CI.
- Bugs/fixes:
  - ruff UP017 (timezone.utc -> UTC), mypy unused ignore in db.py.
  - IAM binding failed right after creating the SA (propagation). Added a retry loop in setup_gcp.sh.
  - Cloud Build failed: new projects run builds as the compute default SA with no roles. Added a least-privilege `scout-build` SA instead of giving the compute SA Editor.
  - `/healthz` returned Google's own 404 on Cloud Run: the front end reserves some paths ending in "z". Renamed to `/health`.
  - Every request 500'd in prod: FastAPI 0.165.1's built-in telemetry calls `opentelemetry._logs.get_logger()` with a signature that breaks on opentelemetry-api 1.46.0 (`TypeError: get_logger() takes 1 positional argument...`). Local venv had 1.45.3 so tests passed. Fix: pin opentelemetry-api==1.45.3 and install from a full lock file (requirements.lock, via `uv pip compile`) in Docker, CI and locally.
  - Tracebacks were split into one log entry per line because uvicorn used its own text logging. Added scout/web/serve.py (uvicorn with log_config=None) so they go through the JSON formatter.
- Mostly AI-written: everything under scout/, tests/, deploy/, migrations/, Makefile, pyproject.toml, Dockerfile, .github/.
- Open design point for C5: llm_calls, guardrail_events and the filing cache are writes that happen during agent nodes, which run as the read-only role. Options: a narrow append-only telemetry role, or route those writes through a small writer-side logger. Decide before C5.

## LLM smoke check (C1)

## External code and docs adapted
<!-- URL, file, one-line reason. Must match the "# Adapted from" comments in code. -->

## Later
