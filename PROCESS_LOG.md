# Process Log: Agam (CSCI 599 A4, Exposure Scout)

## AI tools used

Claude Code (Claude Opus 5.5) wrote almost all of the code, tests and docs. The app itself calls NVIDIA NIM models. This log was drafted by Claude Code from my dev notes, as allowed on Piazza, and edited by me.

## Development narrative

I picked the problem: if a supplier like TSMC goes down, which companies have disclosed exposure, answered from live SEC filings. Before any code I wrote the spec files (AGENTS.md, SOUL.md, PLAN.md) and turned my A3 deductions into rules: memory recall is plain SQL, every integration is our own code, every date shows a timezone. I set up the GCP project and Neon, added separate database roles so the agent can't rewrite reports, and picked the NIM models from a smoke test. Claude then built it phase by phase and deployed after each one. Near the end I was away, so I let it make smaller calls, approve three paused runs and write the gold labels. All of that is logged in docs/DEV_NOTES.md.

## AI-generated code attribution

Mostly AI-written: everything under scout/, tests/, evals/, scripts/, deploy/ and migrations/. Nothing was copied from tutorials or repos. htmx is vendored unmodified.

## Verification

Done meant working on Cloud Run, checked with smoke_deployed.py and demo_check.py. Every guardrail has a test that shows it blocking, and CI runs ruff, mypy and pytest. Numbers in the report come only from results files, which were read before going in.

## What I learned

Keyword-only search is a real reason for an iterative agent: single-shot found nothing for Corning, and the agent's recall was 4.5x higher at the same precision. A code check beats asking the model to be careful, but an exact-quote check can't tell direction, since "supply" reads both ways. And writing the rules down first kept the AI from repeating my A3 mistakes.
