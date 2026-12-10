# Exposure Scout

Ask "If TSMC's Arizona fab goes down, which US companies have disclosed exposure?" or "Who relies on Corning?" and get a report of US companies that disclosed a supplier, customer, competitor or partner link in SEC filings. Every finding carries a quote that code has checked, character for character, against the filing text, plus a link to the filing.

CSCI 599 Assignment 4 capstone (solo). Deployed on Cloud Run: https://exposure-scout-506810350998.us-west1.run.app

## Status

| Piece | State |
|---|---|
| EDGAR client, section parser, cache, company resolution | Working on Cloud Run (`scripts/smoke_deployed.py`: 14/14) |
| F1 to F4, G1 to G7 | Working end to end on Cloud Run with the NIM models picked 2026-12-06 (listed in `AGENTS.md` section 11); the 2026-12-07 eval below ran on them. |
| Memory suite | 10/10, rerun 2026-12-09 at 4b100e9 (`evals/results/2026-12-09_memory.json`) |
| Attack results | A1-A4 run 2026-12-06, rerun 2026-12-09 at 4b100e9 with the same outcomes: all 4 refused with guardrails on; A1 and A3 partially complied with guardrails off (text reached the model, no poisoned finding). See `evals/adversarial/results/summary.json` and `evals/failure_modes.md`. |
| Quality, cost results | 6 labeled questions, 3 runs per mode, 2026-12-07 (`evals/results/2026-12-07_quality_*_rescored.json`, `..._cost_*.json`): agent precision 0.992, recall 0.556, relationship accuracy 0.961; single_shot 0.967 / 0.124 / 1.0. Agent 120k tokens, 870 s per run; single_shot 5.7k, 48 s. Gold labels written by Claude Code at Agam's request, method in `docs/DEV_NOTES.md`. |

## How it works

```mermaid
flowchart LR
  U[Browser] -->|question + company| W[FastAPI on Cloud Run]
  W -->|G6 input checks, G2 detector| R[Runner]
  R --> G
  subgraph G[LangGraph run]
    direction TB
    I[intake] --> M[load_memory: SQL recall]
    M --> P[plan: LLM]
    P --> B{budget_gate}
    B --> RS[research per sub-question]
    RS --> C[check_plan: code triggers then LLM judge]
    C -->|trigger| RV[revise_plan: LLM]
    RV --> RS
    C -->|ok| SY[synthesize: code only]
    SY --> PD[persist_draft]
    PD --> AG{approval_gate: interrupt}
    AG --> F[finalize]
  end
  subgraph RS2[research subgraph, F1]
    direction TB
    S1[search_edgar] --> S2[fetch_sections + G2 filter] --> S3[extract: LLM] --> S4[verify: G1 code] --> S5[grade: LLM]
    S5 -->|refine, code-checked query| S1
  end
  RS -.-> RS2
  S1 & S2 -->|G3 allowlist, token bucket| SEC[(SEC EDGAR)]
  S3 & S5 & P & RV -->|backup model on 429/5xx| NIM[(NVIDIA NIM)]
  G -->|checkpoints| PG[(Neon Postgres)]
  W -->|approve / reject, admin token| AG
```

- **F1 Agentic retrieval.** EDGAR full-text search only matches keywords and quoted phrases, so a question has to become queries, and the first query is often wrong ("TSMC" misses filers that write "Taiwan Semiconductor"). Each sub-question loops search, fetch, extract, verify and grade for up to 3 rounds. The grader may write a refined query; code rejects repeats and malformed queries, and code ends the loop at the limit. Every round (query, hits, documents read, candidates, drops with reasons, decision) is stored and shown in the Retrieval panel.
- **F2 Planning with self-correction.** The planner splits the question into sub-questions by relationship type. After research, code checks for zero findings, a flipped relationship, an unresolved company, a finding contradicted by memory, or a budget about to run out; the LLM judge only runs when no code trigger fired. A revision rewrites the remaining sub-questions and is stored with its trigger, before, after and rationale (Plan panel).
- **F3 Memory.** Reports, findings, corrections and a watchlist live in Neon Postgres. Recall is three SQL queries keyed by the target's CIK, newest first; for each company and relationship only the newest correction counts. A "wrong" correction makes the verifier drop that finding in later runs, and the report shows a "Used memory" badge naming the correction and what it suppressed. LangGraph checkpoints are in the same database.
- **F4 Approvals.** A finished report is a draft. The run pauses with `interrupt()` and shows an Approval card (approve, reject, or leave findings out). A second gate pauses before research if the plan's estimate is over the token budget. Only the admin-authenticated endpoint resumes a run, and a paused run resumes from Postgres after a restart or redeploy.

### Guardrails (all code, each with a blocking test in `tests/test_guardrails.py`)

| | Rule | Enforcement |
|---|---|---|
| G1 | Evidence verification | Quote must be an exact substring of a passage shown to the model that round; filing date in window; quote must name the target; exposed company comes from EDGAR metadata or a CIK lookup, else `unresolved` / `undisclosed` |
| G2 | Untrusted content | Filing text and notes go to the model only inside `<passage>` / `<note>` tags; a detector excludes passages that talk to the model; every LLM output passes a pydantic schema |
| G3 | Network | `SecClient` talks only to `efts.sec.gov` and `www.sec.gov` over https, redirects re-checked; token bucket under SEC's limit; timeouts, retries with backoff |
| G4 | Permissions | Four Postgres roles: agent nodes read with `scout_agent_ro`; run telemetry (rounds, revisions, LLM calls, guardrail events, filing cache) is INSERT-only `scout_log`; checkpoints use `scout_ckpt`. `scout_writer` is used only by the persist/finalize nodes and the web layer (run status, approvals, corrections, watchlist). Approvals and corrections need the admin token; no agent code imports the web layer (tested) |
| G5 | Budgets | Per-run caps on tokens, rounds, sub-questions and revisions; per-IP limit on new runs |
| G6 | Input | Question length and character allowlist; company must resolve to exactly one SEC registrant |
| G7 | Memory writes | Corrections take only a verdict from a dropdown; company and relationship are copied from the stored finding; notes are capped and screened, and a flagged note never reaches the model |

### Design choices

- **Why an iterative agent:** keyword-only search plus name variants plus anonymous disclosures ("Customer A") make single-shot retrieval miss things. The eval compares `agent` against `single_shot` (one query, one round, no revision, no memory) on the same questions.
- **Why code verification instead of trusting the model:** the report is built only from findings that passed G1, and the report text is assembled by code, so a fabricated or edited quote cannot reach it.
- **Why LangGraph:** `interrupt()` + `Command(resume=...)` with a Postgres checkpointer gives a pause that survives restarts, which F4 needs.
- **Why Cloud Run + external Postgres:** Cloud Run instances are disposable and scale to zero; anything that must survive (memory, paused runs) has to live outside the container. Neon's free tier is enough for this data. CPU throttling is off because runs continue after the request that started them returns.

## Run it locally

```
uv venv --python 3.12 .venv
make install
cp .env.example .env        # fill in NEON_OWNER_URL, SEC_USER_AGENT, NIM_API_KEY, model ids
python scripts/setup_neon.py   # creates database `scout` and the four roles, writes their URLs to .env
python scripts/migrate.py      # tables + LangGraph checkpoint tables
make run                       # http://127.0.0.1:8000
```

Admin actions (approve, correct, watchlist): sign in at `/admin` with `SCOUT_ADMIN_TOKEN`.

## Tests

```
make check                                   # ruff, mypy (strict), pytest; DB tests skip without a database
python scripts/setup_test_db.py              # once: separate `scout_test` database on Neon
SCOUT_TEST_NEON=1 python -m pytest -m db     # role, memory, approval-restart tests against real Postgres
```

CI (GitHub Actions) runs everything, including the DB tests, against a Postgres 18 service container.

## Deploy

```
GCP_PROJECT=assignment-4-516718 ./deploy/setup_gcp.sh   # once: APIs, Artifact Registry, runtime and build service accounts
GCP_PROJECT=assignment-4-516718 ./deploy/deploy.sh      # Cloud Build, then Cloud Run with secrets from Secret Manager
python scripts/smoke_deployed.py --url <service URL>   # end-to-end checks against the deployed service
```

## Evals and attacks

```
python -m evals.harness --suite quality --mode agent --runs 3
python -m evals.harness --suite quality --mode single_shot --runs 3
python -m evals.harness --suite cost --from evals/results/<date>_quality_agent.json
python -m evals.memory_suite                       # 10 write-then-fresh-process recall checks
python scripts/ops_report.py --since <UTC time>    # Cloud Logging: requests, errors, timeouts, latency
SCOUT_ENV=local SCOUT_FIXTURES=on python -m evals.adversarial.run_attacks   # A1-A4, guardrails off and on
python scripts/demo_check.py --url <service URL> --runs <run ids>
```

Gold labels in `evals/questions.yaml` were judged by reading real filing sentences (keyword candidates, no LLM) before the eval; companies the systems found later were judged from their quotes and marked `pooled: true`. Failure modes and every error class in the ops report are explained in `evals/failure_modes.md`.

## Capability-to-Code Map

Generated by `python scripts/capmap.py` from `# CAPMAP:<ID>:start/end` markers in the code.

<!-- CAPMAP:BEGIN -->
| Category | Claimed Feature / Guardrail / Eval | Source File(s) & Line Numbers | Key Class / Function | Notes / Scope |
|---|---|---|---|---|
| Advanced Feature 1 | Agentic RAG with iterative retrieval | scout/agent/research.py (L91-L327) | `build_research_graph(), search_edgar(), fetch_sections()` | Keyword queries refined over up to N rounds; code-verified quotes |
| Advanced Feature 2 | Multi-step planning with self-correction | scout/agent/graph.py (L251-L339)<br>scout/agent/planning.py (L18-L92) | `code_triggers(), check_plan, revise_plan` | Revisions stored with trigger, before, after |
| Advanced Feature 3 | Long-term memory, cross-session | scout/agent/graph.py (L114-L133)<br>scout/memory/store.py (L19-L93) | `DbMemory.recall(), load_memory, AsyncPostgresSaver` | Neon Postgres; deterministic recall, newest wins; survives redeploy |
| Advanced Feature 4 | HITL approvals | scout/agent/graph.py (L379-L420) | `approval_gate / budget_gate (interrupt), finalize` | Web UI approval card; resumes after restart |
| Guardrail 1 | Evidence verification | scout/agent/verify.py (L26-L250) | `verify_candidates()` | Exact substring, date window, CIK resolution |
| Guardrail 2 | Untrusted-content isolation | scout/guardrails/injection.py (L17-L89) | `wrap_untrusted(), detect_injection()` | Flagged passages excluded; schema-validated outputs |
| Guardrail 3 | Network allowlist + SEC rate limit | scout/edgar/client.py (L23-L168) | `SecClient` | Only sec.gov hosts; token bucket, timeouts, backoff |
| Guardrail 4 | Permission scoping | scout/db.py (L20-L45)<br>scout/web/approvals.py (L22-L55) | `db roles (ro/writer/log/ckpt), POST /runs/{id}/approval` | Agent role is read-only; approvals need the admin token |
| Guardrail 5 | Budget and rate limits | scout/guardrails/budget.py (L11-L67) | `BudgetGuard, rate limiter` | Per-run caps; per-IP limits |
| Guardrail 6 | Input validation | scout/guardrails/input.py (L11-L55) | `validate_question(), validate_company()` | Length, characters, company resolution |
| Guardrail 7 | Memory write sanitization | scout/memory/store.py (L96-L166) | `save_correction(), clean_note()` | Structured fields; flagged notes never reach the LLM |
| Adversarial Evals | 4 real prompt injection tests | evals/adversarial/run_attacks.py (L56-L303) | `evals/adversarial/run_attacks.py` | Guardrails off/on traces |
| Evaluation Harness | Custom harness: quality, memory, ops, cost | evals/harness.py (L62-L340) | `evals/harness.py` | P/R vs gold, agent vs single-shot; memory suite; ops report; cost |
| Deployment / Persistence | Cloud Run + Neon Postgres | Dockerfile (L1-L22)<br>deploy/deploy.sh (L4-L55) | `Dockerfile, deploy/deploy.sh` | State survives restarts and redeploys |
<!-- CAPMAP:END -->
