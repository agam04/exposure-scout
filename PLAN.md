# PLAN.md

One phase at a time. Stop after each phase, show Agam what you verified, and give him 3 questions about the code. If a phase runs over by half a day, stop and say so.

**Rule: deploy on day 1, and keep it deployed.** Every phase ends with the deployed service working, not just local.

**Cut order if time runs short:** Gate 2 (budget approval), then attack A4, then the third eval run. Never cut F1 to F4 Gate 1, G1 to G7, attacks A1 to A3, the memory tests, or the capability map.

**Agam's parallel track (start day 1):** label `evals/questions.yaml` (about 25 questions with gold companies, each checked against a real filing). Pick 3 demo questions.

---

## C0. Scaffold and deploy hello (half a day)

- Repo layout: `scout/` (app), `scout/edgar/`, `scout/agent/`, `scout/memory/`, `scout/guardrails/`, `scout/web/`, `evals/`, `scripts/`, `tests/`, `deploy/`, `docs/`.
- `pyproject.toml` / `requirements.txt` with exact pins, ruff, mypy, pytest, a Makefile (`make check` = lint + types + tests).
- Neon connection, migrations (alembic or plain SQL files), the two DB roles (`scout_agent_ro`, `scout_writer`). Ask Agam for connection strings.
- Dockerfile (non-root), `deploy/deploy.sh` for Cloud Run, Secret Manager for secrets, JSON logging. Ask before creating any GCP resource.
- `/health` (no outside calls; Cloud Run reserves `/healthz`) and an empty page.

**Done when:** the deployed URL serves the page, `/health` is green, and `make check` passes in CI.

## C1. EDGAR client + LLM smoke check (half a day)

- `SecClient`: allowlist (G3), token bucket, timeouts, retry with backoff, User-Agent from env.
- `search_edgar`, `fetch_sections` with section parsing and passage offsets, a Postgres cache by accession number.
- Company resolution from SEC `company_tickers.json` (cached).
- NIM client behind a small interface, with per-node model config, the backup model on 429/5xx, and every call logged to `llm_calls`.
- Smoke check: 5 structured-output calls with a pydantic schema on the candidate models. Report parse rate and latency in `docs/DEV_NOTES.md`, then **ask Agam to pick the models**.

**Done when:** `python -m scout.edgar.cli search "TSMC" --forms 10-K` and `fetch` work from the deployed container (one-off Cloud Run job or a debug endpoint behind the admin token), and the client tests pass (allowlist refusal, retry, rate limit).

## C2. F1 research loop + G1, G2 (1 day)

- `research` subgraph: search, fetch, extract, verify (G1), grade, refine or done or give up. Round limit in config.
- G2 wrapping and injection detector on every passage.
- Store rounds, queries, hits, drops with reasons.
- A bare run page that shows the Report and Retrieval panels.

**Done when:** one real question shows 2+ rounds with a refined query for at least one sub-question on the deployed service, every finding has a verified quote, and the tests pass (fabricated quote dropped, flagged passage excluded, round limit).

## C3. F2 plan, check, revise + G5 (1 day)

- Plan node, check_plan (code checks then LLM judge), revise_plan, `plan_revisions`.
- G5 budget caps with the `budget_exceeded` status.
- Plan panel with the "Plan revised" marker.
- The `single_shot` mode for the eval.

**Done when:** a real run on the deployed service produces a revision with a readable trigger, each trigger type has a test, and Agam has looked at one revision.

## C4. F3 memory + G7 (1 day)

- Tables: reports, findings, citations, watchlist, corrections. Correction UI with dropdowns plus a note (G7).
- `load_memory`: deterministic SQL, newest first, newest wins. `applied_memory_ids` on the plan. The verifier applies corrections. The "Used memory" badge.
- `PostgresSaver` checkpointer.
- The three required memory tests from AGENTS.md section 5 F3, run against a real Postgres.

**Done when:** on the deployed service, you add a correction, redeploy (new revision), ask again in a fresh session, and the badge shows the correction and the finding is suppressed. The tests pass.

## C5. F4 approvals + G4 (1 day)

- `approval_gate` with `interrupt()`: Gate 1 (publish) and Gate 2 (budget). The Approval card in the UI, with the admin token required.
- G4: the agent uses the read-only role; only persist and the approval endpoint write.
- Test: pause, restart the container, approve from the UI, the run resumes and publishes.

**Done when:** that works on the deployed service, including the restart.

## C6. Guardrails pass, G6 + Guardrails panel (half a day)

- G6 input validation and the per-IP rate limit. A `guardrail_events` row for every rule. The Guardrails panel.
- A blocking test for each of G1 to G7, all in one test file so it is easy to show.

**Done when:** `pytest tests/test_guardrails.py` passes and every rule shows up in the panel at least once during the tests.

## C7. Evals and attacks (1 day)

- `evals/harness.py` with the quality, memory, ops and cost suites. Agent and single_shot, 3 runs each, on Agam's labeled questions.
- `evals/adversarial/run_attacks.py` with A1 to A4, guardrails off and on, saved traces.
- `scripts/ops_report.py` against Cloud Logging. Explain or fix every error class.
- `evals/failure_modes.md` with facts from the runs.

**Done when:** every results file exists, each attack has a JSON record with run ids for both runs, the ops report has no unexplained errors, and Agam has reviewed the numbers.

## C8. Demo mode, README, final check (half a day)

- `scripts/demo_check.py`: runs the 3 demo questions against the deployed URL and confirms each feature's panel has evidence (rounds > 1, a revision exists, the memory badge is present, the approval card shows up, a guardrail event fired). Run it right before recording.
- README: what it is, architecture diagram (mermaid), setup, run, deploy, rerun evals, and the Capability-to-Code Map from `scripts/capmap.py`.
- Check every number in the README against `evals/results/`.
- Make sure `docs/DEV_NOTES.md` has what Agam needs for the process log.

**Done when:** `python scripts/capmap.py --check` passes, `scripts/demo_check.py` is all green against the deployed URL, and a fresh clone can follow the README.

---

## Not for Claude Code

Agam does these himself: gold labels, PROCESS_LOG.md, the slides, the video, and the final wording of the eval report. See `docs/DEMO_AND_RUBRIC.md`.

Update 2026-12-07: Agam later asked Claude Code to draft the gold labels, PROCESS_LOG.md (allowed by a course Piazza post) and the slides; Agam reviewed and edited them. This overrides the rule above, SOUL.md rule 13 and the CLAUDE.md line for those items. Details in `docs/DEV_NOTES.md`.
