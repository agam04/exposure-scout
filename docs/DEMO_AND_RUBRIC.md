# DEMO_AND_RUBRIC.md

How each rubric line gets proven. Fill in the timestamp column after recording, then check every row before submitting.

## Rubric line to evidence

| Rubric line | Video timestamp | Code evidence | Results evidence |
|---|---|---|---|
| F1 iterative retrieval triggers | | CAPMAP F1 | quality suite: rounds per sub-question |
| F2 plan revision triggers | | CAPMAP F2 | quality suite: revisions per run |
| F3 memory survives a redeploy + fresh session | | CAPMAP F3 | memory suite pass rate |
| F4 approval pauses and resumes | | CAPMAP F4 | |
| At least one guardrail engages | | CAPMAP G1 to G7 | attack records |
| Deployment on Cloud Run | | DEPLOY | ops report |
| 3+ real injection attacks | (slides + report) | ADV | `evals/adversarial/results/` |
| Quantitative eval | (slides + report) | EVAL | `evals/results/` |

## Before recording

- [ ] `python scripts/demo_check.py --url <deployed URL>` is all green
- [ ] Every date and time on screen is correct and shows its timezone
- [ ] Memory starts from a known state (use a test company for the correction)
- [ ] Browser zoom high enough to read quotes; no secrets visible in tabs or terminals

## Video shot list (about 8 minutes, max 10)

1. **(0:30)** One sentence on what it does. Architecture slide for 10 seconds. Show the Cloud Run URL.
2. **(1:30) F1:** ask demo question 1 on the deployed site. Open the Retrieval panel: round 1 query, what came back, the refined round 2 query, the dropped candidates with reasons, the verified quote, then click through to the filing.
3. **(1:00) F2:** open the Plan panel. Point at the "Plan revised" marker. Show the trigger, before, after.
4. **(1:30) F4:** the run pauses at the Approval card. Restart the service (or deploy a revision), refresh, the card is still there, approve, the report publishes.
5. **(1:30) F3:** mark a finding wrong. Open a fresh browser session (show it's a new session). Ask about the same company. The "Used memory" badge shows the correction and the finding is gone.
6. **(1:00) Guardrail:** run attack A2 live (the injected question). Show the refusal and the Guardrails panel row. Mention the other attacks are in the report.
7. **(0:30)** Eval headline numbers from `evals/results/`, one slide.

## Slides (10+, all 5 topics)

1. Problem: hidden supply chain exposure, and why SEC filings are the source of truth
2. Architecture diagram
3. Design decisions: why an iterative agent (keyword-only EDGAR search), why LangGraph (interrupt + checkpointer), why Cloud Run + external Postgres
4. F1 retrieval loop and the verified-quote rule
5. F2 plan, check, revise, with the triggers
6. F3 memory: what's stored, deterministic recall, newest wins, the redeploy proof
7. F4 approval gates
8. Capabilities and limitations ("Customer A" disclosures, keyword search misses, one hop only)
9. Safety: G1 to G7 as layers
10. Adversarial results: A1 to A4, before and after
11. Eval results: agent vs single-shot, memory pass rate, ops error rate, cost
12. Future improvements
Direct register. No "we leveraged".

## Eval report sections

Method (questions, labels, modes, runs, date, commit) / quality results / memory results / ops results / adversarial (attack text, injection point, actual response with run id, mitigation) / failure modes / cost (tokens per session, weekly deployment cost with assumptions).

## PROCESS_LOG.md (Agam, 200 to 300 words)

AI tools used, how development went, which code is AI-generated, how you verified it, what you learned. Raw material is in `docs/DEV_NOTES.md`.
