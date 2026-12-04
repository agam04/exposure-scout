# DEV_NOTES.md

Raw log, appended by Claude Code after each phase. Facts only. Agam turns this into PROCESS_LOG.md.

## Phase log
<!-- For each phase: date, what changed, what was verified on the deployed service and how, bugs and fixes, mostly AI-written files -->

### C0 scaffold (2026-12-03, in progress)
- Changed: package layout (scout/{edgar,agent,memory,guardrails,web}), exact pins (requirements*.txt), pyproject (ruff, mypy strict, pytest), Makefile, settings with SecretStr, JSON logging for Cloud Logging, UTC/display-tz helpers, /healthz + index page, plain-SQL migration runner, Neon role SQL, non-root Dockerfile, Cloud Build + Cloud Run deploy script, GCP setup script, GitHub Actions CI with a Postgres 17 service.
- Verified locally: `make check` = ruff clean, mypy strict clean, 11 passed, 1 skipped (test_db needs TEST_DATABASE_URL; runs in CI).
- Timezone tests: near-midnight UTC (shows previous day in LA), PDT in summer, DST switch on 2026-11-01, naive datetimes refused.
- Config refuses SCOUT_GUARDRAILS=off and SCOUT_FIXTURES=on unless SCOUT_ENV=local (tested).
- Not yet verified on the deployed service: waiting on GCP project choice and Neon connection strings.
- Bugs/fixes: ruff UP017 (timezone.utc -> UTC), mypy unused ignore in db.py.
- Mostly AI-written: everything under scout/, tests/, deploy/, migrations/, Makefile, pyproject.toml, Dockerfile, .github/.
- Open design point for C5: llm_calls, guardrail_events and the filing cache are writes that happen during agent nodes, which run as the read-only role. Options: a narrow append-only telemetry role, or route those writes through a small writer-side logger. Decide before C5.

## LLM smoke check (C1)

## External code and docs adapted
<!-- URL, file, one-line reason. Must match the "# Adapted from" comments in code. -->

## Later
