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

### C1 EDGAR client + LLM smoke check (2026-12-05, EDGAR half done; LLM half waiting on NIM_API_KEY)
- Decision (Agam, 2026-12-04): third DB role `scout_log`, INSERT only on filing_cache, llm_calls, guardrail_events. The agent process never holds a credential that can rewrite reports, corrections or approvals.
- Changed:
  - migrations/0002_c1_cache_logs.sql: filing_cache (PK accession+doc_url, sections/passages jsonb), llm_calls, guardrail_events. scripts/setup_neon.py now also creates scout_log; DATABASE_URL_LOG added to .env and Secret Manager.
  - scout/edgar/client.py SecClient (G3): https + {efts.sec.gov, www.sec.gov} only, redirects followed by hand and re-checked, fixture:// only when SCOUT_FIXTURES=on and SCOUT_ENV=local, token bucket (min(SEC_MAX_RPS, 8)/s), 20s timeout (5s connect), 4 attempts with exponential backoff + jitter on 429/5xx/timeouts, Retry-After honored, structured SecError(kind, url, status, attempts).
  - scout/edgar/search.py search_edgar: efts params q/forms/dateRange/startdt/enddt, dedupe by (accession, file), filing window re-enforced client side.
  - scout/edgar/sections.py: stdlib HTMLParser to text (0.08s on a 2.9 MB 10-K), one whitespace rule (normalize_ws) shared with G1, Item 1/1A/7 for 10-K (20-F and 10-Q maps too), concentration-note windows, passages ~1500 chars with exact offsets.
  - scout/edgar/fetch.py fetch_sections + PostgresCache (read via scout_agent_ro, insert via scout_log).
  - scout/edgar/companies.py: company_tickers.json index, resolve by ticker / small alias table / exact normalized name with a single CIK. No fuzzy match: ambiguous or unknown stays unresolved.
  - scout/guardrails/events.py: guardrail_events sink (DB via scout_log + JSON log). Input is stored only as a 16-char sha256 prefix.
  - scout/web/auth.py (admin token, hmac.compare_digest, failed attempts logged as G4) and scout/web/debug.py (/debug/edgar/search, /fetch, /resolve).
  - scout/llm/nim.py NimClient: per-node model config, backup model only on 429/5xx/timeout/transport (not on 4xx or schema errors), schema sent as nvext.guided_json or response_format json_schema (NIM_STRUCTURED_MODE), pydantic validation always, one repair try, every attempt logged to llm_calls (no prompt or reply text logged).
  - scout/agent/schemas.py: Candidate/Extraction schema (used by the smoke check and C2).
  - scripts/llm_smoke.py: N calls per model x mode on real TSMC passages from GSI Technology's 10-K; writes evals/results/<date>_llm_smoke.json (parse ok, first-try ok, p50 latency, exact-quote rate).
- Verified locally: make check: 54 passed, 4 skipped (DB tests need a URL). Role tests against Neon (TEST_URL_* set): 3 passed. Probes on Neon: scout_log INSERT allowed; SELECT/UPDATE/DELETE and INSERT into app_meta denied; scout_agent_ro SELECT allowed, INSERT denied.
- Verified live (laptop): `python -m scout.edgar.cli search "TSMC" --forms 10-K` total=33 over the last 365 days. fetch of GSI 10-K: 3 sections, 165 passages, first fetch 1.5s, second 0.6s from cache (cached=True). resolve Corning -> GLW CIK 0000024741, TSMC -> TSM, Samsung -> unresolved.
- Verified on Cloud Run (commit 311fb67, 2026-12-06 01:43 UTC): /debug/edgar/search without token 401 (and a G4 guardrail_events row appeared in Neon, written by scout_log); with token total 33; /fetch Ambiq 10-K 393,962 chars, 3 sections, 223 passages in 1.31s, second call cached=True in 0.59s; /resolve Corning -> GLW; /fetch with https://evil.example/x -> 502 bad_doc_url.
- Bugs and fixes:
  - Intel's 10-K has Item headings only in a cross-reference index at the end, so the parser picked a 226-char "mdna" slice. Fix: if found items cover < 15% of the text, keep the whole document (capped at 700k chars) as one "document" section.
  - TokenBucket could spin forever with a fake clock: tokens stuck at 0.9999999 after float rounding. Fix: 1e-9 tolerance and a 1 ms minimum sleep. Found by the rate-limit test hanging.
- NIM structured output: docs for self-hosted NIM recommend nvext.guided_json; VLM NIM docs show response_format json_schema. Not confirmed for the hosted integrate.api.nvidia.com endpoint, so the client supports both and the smoke check measures both. Sources: https://docs.nvidia.com/nim/large-language-models/latest/structured-generation.html , https://docs.nvidia.com/nim/vision-language-models/1.3.1/structured-generation.html
- Hosted model list (GET /v1/models, no key needed, 2026-12-05): 32 ids. Smoke candidates: nvidia/nemotron-3.5-super-vl-120b-a12b, nvidia/nemotron-3.5-lightning-30b-a3b, nvidia/nemotron-3-ultra-550b-a55b, mistralai/mistral-large-4-1t-a52b, z-ai/glm-5.3-flash, minimaxai/minimax-m3.1-flash, moonshotai/kimi-k3.1-pro.
- NOT done yet: the smoke check has not run (NIM_API_KEY is empty), so there are no parse-rate or latency numbers and no model pick. C1 is not closed until Agam picks models from evals/results/<date>_llm_smoke.json.
- Mostly AI-written: all files above.

## LLM smoke check (C1)
Not run yet: waiting on NIM_API_KEY. Command: `python scripts/llm_smoke.py --n 5` (writes evals/results/<date>_llm_smoke.json).

## External code and docs adapted
<!-- URL, file, one-line reason. Must match the "# Adapted from" comments in code. -->

## Later
