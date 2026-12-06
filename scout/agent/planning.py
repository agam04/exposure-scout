"""F2: check the plan against the evidence (code first), then revise.

Code triggers (deterministic, each has a test):
  zero_findings         a sub-question ended with no verified findings
  relationship_flipped  evidence shows a different relationship than the sub-question expected
  unresolved_company    a finding names a company that does not resolve to a CIK
  contradicts_memory    a candidate matched a stored "wrong" correction (F3)
  budget_near           tokens used are past 80% of the cap with sub-questions still pending
The LLM judge runs only when no code trigger fired, to catch what rules cannot (off-topic evidence).
"""

from __future__ import annotations

from typing import Any

from scout.guardrails.budget import BudgetGuard

# CAPMAP:F2:start
TRIGGER_ORDER = [
    "contradicts_memory",
    "relationship_flipped",
    "zero_findings",
    "unresolved_company",
    "budget_near",
]


def code_triggers(
    plan: list[dict[str, Any]],
    results: list[dict[str, Any]],
    *,
    tokens: int,
    budget: BudgetGuard,
    pending: int = 0,
) -> list[dict[str, Any]]:
    by_id = {sq["id"]: sq for sq in plan}
    out: list[dict[str, Any]] = []
    for r in results:
        if r.get("checked"):
            continue  # already judged in an earlier check; do not re-trigger on old evidence
        sq = by_id.get(r["sub_question"]["id"], r["sub_question"])
        expected = sq["relationship_type"]
        roles = r.get("roles", [])
        if r.get("correction_drops"):
            out.append(
                {
                    "type": "contradicts_memory",
                    "sub_question_id": sq["id"],
                    "detail": f"{r['correction_drops']} candidate(s) matched a stored correction and were dropped",
                }
            )
        if roles and expected not in roles:
            out.append(
                {
                    "type": "relationship_flipped",
                    "sub_question_id": sq["id"],
                    "detail": f"expected {expected}, evidence shows {sorted(set(roles))}",
                }
            )
        elif not roles:
            out.append(
                {
                    "type": "zero_findings",
                    "sub_question_id": sq["id"],
                    "detail": f"no verified findings after {r.get('rounds', 0)} round(s)"
                    f", queries {r.get('queries', [])}",
                }
            )
        if r.get("unresolved"):
            out.append(
                {
                    "type": "unresolved_company",
                    "sub_question_id": sq["id"],
                    "detail": f"{r['unresolved']} finding(s) name a company with no SEC CIK",
                }
            )
    if pending and budget.tokens_near(tokens):
        out.append(
            {
                "type": "budget_near",
                "sub_question_id": None,
                "detail": f"{tokens} of {budget.max_tokens} tokens used",
            }
        )
    return sorted(out, key=lambda t: TRIGGER_ORDER.index(t["type"]))


def primary_trigger(triggers: list[dict[str, Any]]) -> str:
    return triggers[0]["type"] if triggers else "judge"


# CAPMAP:F2:end
