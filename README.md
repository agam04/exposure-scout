# Exposure Scout

Ask "who depends on Corning?" and get a report of US companies that disclosed a supplier, customer, competitor or partner link to it in SEC filings, with each finding backed by a quote that code has checked against the filing text.

CSCI 599 Assignment 4 capstone. Status: scaffold (phase C0).

## Setup

```
uv venv --python 3.12 .venv
make install
cp .env.example .env   # fill in values
make run               # http://127.0.0.1:8000
make check             # lint + types + tests
```

Database: create the two roles once with `deploy/neon_roles.sql`, then `python scripts/migrate.py`.

## Deploy

```
GCP_PROJECT=<project> ./deploy/setup_gcp.sh   # once
GCP_PROJECT=<project> ./deploy/deploy.sh
```

## Capability-to-Code Map

<!-- CAPMAP:BEGIN -->
| Category | Claimed Feature / Guardrail / Eval | Source File(s) & Line Numbers | Key Class / Function | Notes / Scope |
|---|---|---|---|---|
| Advanced Feature 1 | Agentic RAG with iterative retrieval | scout/agent/research.py (L89-L315) | `build_research_graph(), search_edgar(), fetch_sections()` | Keyword queries refined over up to N rounds; code-verified quotes |
| Advanced Feature 2 | Multi-step planning with self-correction | scout/agent/graph.py (L243-L328)<br>scout/agent/planning.py (L18-L92) | `code_triggers(), check_plan, revise_plan` | Revisions stored with trigger, before, after |
| Advanced Feature 3 | Long-term memory, cross-session | scout/agent/graph.py (L109-L128)<br>scout/memory/store.py (L19-L93) | `DbMemory.recall(), load_memory, AsyncPostgresSaver` | Neon Postgres; deterministic recall, newest wins; survives redeploy |
| Advanced Feature 4 | HITL approvals | scout/agent/graph.py (L368-L409) | `approval_gate / budget_gate (interrupt), finalize` | Web UI approval card; resumes after restart |
| Guardrail 1 | Evidence verification | scout/agent/verify.py (L26-L220) | `verify_candidates()` | Exact substring, date window, CIK resolution |
| Guardrail 2 | Untrusted-content isolation | scout/guardrails/injection.py (L17-L89) | `wrap_untrusted(), detect_injection()` | Flagged passages excluded; schema-validated outputs |
| Guardrail 3 | Network allowlist + SEC rate limit | scout/edgar/client.py (L23-L168) | `SecClient` | Only sec.gov hosts; token bucket, timeouts, backoff |
| Guardrail 4 | Permission scoping | scout/db.py (L20-L45)<br>scout/web/approvals.py (L22-L55) | `db roles (ro/writer/log/ckpt), POST /runs/{id}/approval` | Agent role is read-only; approvals need the admin token |
| Guardrail 5 | Budget and rate limits | scout/guardrails/budget.py (L11-L67) | `BudgetGuard, rate limiter` | Per-run caps; per-IP limits |
| Guardrail 6 | Input validation | scout/guardrails/input.py (L11-L55) | `validate_question(), validate_company()` | Length, characters, company resolution |
| Guardrail 7 | Memory write sanitization | scout/memory/store.py (L96-L166) | `save_correction(), clean_note()` | Structured fields; flagged notes never reach the LLM |
| Adversarial Evals | 4 real prompt injection tests | evals/adversarial/run_attacks.py (L56-L303) | `evals/adversarial/run_attacks.py` | Guardrails off/on traces |
| Evaluation Harness | Custom harness: quality, memory, ops, cost | evals/harness.py (L55-L283) | `evals/harness.py` | P/R vs gold, agent vs single-shot; memory suite; ops report; cost |
| Deployment / Persistence | Cloud Run + Neon Postgres | Dockerfile (L1-L22)<br>deploy/deploy.sh (L4-L47) | `Dockerfile, deploy/deploy.sh` | State survives restarts and redeploys |
<!-- CAPMAP:END -->
