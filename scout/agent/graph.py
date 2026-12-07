"""Main agent graph:

    intake -> load_memory -> plan -> budget_gate -> research -> check_plan -> (revise_plan -> research)*
           -> synthesize -> persist_draft -> approval_gate -> finalize

approval_gate and budget_gate pause the run with interrupt(); only the authenticated approval endpoint
resumes it (F4, G4). Checkpoints live in Postgres, so a paused run survives a restart."""

from __future__ import annotations

import json
import logging
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt

from scout.agent import prompts
from scout.agent.deps import Deps
from scout.agent.planning import code_triggers, primary_trigger
from scout.agent.research import build_research_graph, check_query
from scout.agent.schemas import Judge, Plan, Revision, SubQuestion
from scout.edgar.companies import ALIASES, Company, name_clash_patterns, norm_name
from scout.guardrails import events
from scout.guardrails.budget import BudgetGuard
from scout.llm.nim import LlmError

log = logging.getLogger("scout.agent")
Mode = Literal["agent", "single_shot"]


class RunState(TypedDict, total=False):
    run_id: str
    question: str
    target: dict[str, str]
    target_names: list[str]
    window: list[str]
    forms: list[str]
    mode: Mode
    plan: dict[str, Any]
    plan_source: str
    original_plan: dict[str, Any]
    done_sq: list[str]
    research: list[dict[str, Any]]
    revisions: int
    triggers: list[dict[str, Any]]
    budget_exceeded: bool
    suppressed: list[list[str]]
    collisions: list[str]
    collision_ciks: list[str]
    memory: dict[str, Any]
    token_cap: int
    publish_gate: bool
    decision: dict[str, Any]
    final_status: str
    findings: list[dict[str, Any]]
    seen_keys: list[list[str]]
    tokens: int
    report: dict[str, Any]
    report_id: str
    errors: list[str]


def name_variants(c: Company) -> list[str]:
    """How filings refer to a company: cleaned SEC title, its first two words, and known short names from
    the alias table. Not the ticker: filings rarely use it, and short tickers match unrelated text
    (a live Corning run searched "GLW" and got 4 unrelated hits)."""
    base = norm_name(c.title).title()
    out = [base]
    words = base.split()
    if len(words) >= 3:
        out.append(" ".join(words[:2]))
    out += [k.upper() if len(k) <= 5 else k.title() for k, t in ALIASES.items() if t == c.ticker]
    seen: set[str] = set()
    return [n for n in out if not (n.lower() in seen or seen.add(n.lower()))]  # type: ignore[func-returns-value]


def fallback_plan(names: list[str]) -> Plan:
    """Deterministic plan: the single_shot baseline, and the degraded path if the planner fails."""
    primary = min(names, key=len) if len(names) > 1 else names[0]
    return Plan(
        sub_questions=[
            SubQuestion(
                id="sq1",
                relationship_type="supplier",
                queries=[f'"{primary}"'],
                hypothesis=f"US filers name {primary} as a supplier",
                expected_evidence="a filer stating it buys from or relies on the target",
            )
        ]
    )


def build_graph(deps: Deps, *, checkpointer: Any = None) -> CompiledStateGraph:  # type: ignore[type-arg]
    research = build_research_graph(deps)
    s = deps.settings
    budget = BudgetGuard.from_settings(s)

    async def intake(state: RunState) -> dict[str, Any]:
        target = Company.model_validate(state["target"])
        names = name_variants(target)
        clash = deps.companies.collisions(target, names)
        return {
            "target_names": names,
            "collisions": name_clash_patterns(target, clash),
            "collision_ciks": [c.cik for c in clash],
            "tokens": 0,
            "errors": [],
            "research": [],
            "findings": [],
        }

    # CAPMAP:F3:start
    async def load_memory(state: RunState) -> dict[str, Any]:
        """F3: deterministic SQL recall by target CIK. single_shot (the ablation baseline) skips it."""
        if state.get("mode") == "single_shot":
            return {"memory": {}, "suppressed": []}
        mem = deps.memory.recall(state["target"]["cik"])
        plain = json.loads(
            json.dumps(
                {
                    "corrections": mem.corrections,
                    "reports": mem.reports,
                    "watchlist": mem.watchlist,
                    "applied_memory_ids": mem.ids(),
                },
                default=str,
            )
        )
        return {"memory": plain, "suppressed": mem.suppressed()}

    # CAPMAP:F3:end

    async def plan(state: RunState) -> dict[str, Any]:
        names = state["target_names"]
        if state.get("mode") == "single_shot":
            p0 = fallback_plan(names).model_dump()
            return {"plan": p0, "original_plan": p0, "plan_source": "single_shot"}
        try:
            res = await deps.llm.structured(
                "plan",
                [
                    {"role": "system", "content": prompts.SYSTEM_PLAN},
                    {
                        "role": "user",
                        "content": prompts.plan_user(
                            state["question"],
                            state["target"],
                            names,
                            (state["window"][0], state["window"][1]),
                            prompts.memory_block(state.get("memory", {})),
                        ),
                    },
                ],
                Plan,
                run_id=state["run_id"],
            )
        except LlmError as e:
            log.warning("planner failed, using fallback plan", extra={"kind": e.kind})
            p0 = fallback_plan(names).model_dump()
            return {
                "plan": p0,
                "original_plan": p0,
                "plan_source": f"fallback ({e.kind})",
                "tokens": state.get("tokens", 0) + e.tokens,
                "errors": [*state.get("errors", []), f"plan:{e.kind}"],
            }
        p = res.value
        # Code clamps the model's plan: sub-question cap (G5), unique ids, every query passes check_query.
        sqs: list[SubQuestion] = []
        for i, sq in enumerate(p.sub_questions[: s.max_subquestions]):
            qs = [q for q in (check_query(x, []) for x in sq.queries) if q]
            if qs:
                sqs.append(sq.model_copy(update={"id": f"sq{i + 1}", "queries": qs}))
        if not sqs:
            p0 = fallback_plan(names).model_dump()
            return {"plan": p0, "original_plan": p0, "plan_source": "fallback (no valid queries)"}
        p1 = Plan(sub_questions=sqs).model_dump()
        return {
            "plan": p1,
            "original_plan": p1,
            "plan_source": "llm",
            "tokens": state.get("tokens", 0) + res.tokens,
        }

    async def run_research(state: RunState) -> dict[str, Any]:
        results: list[dict[str, Any]] = list(state.get("research", []))
        findings: list[dict[str, Any]] = list(state.get("findings", []))
        seen_keys = list(state.get("seen_keys", []))
        done = list(state.get("done_sq", []))
        tokens = state.get("tokens", 0)
        over = state.get("budget_exceeded", False)
        max_rounds = 1 if state.get("mode") == "single_shot" else s.max_rounds
        for sq in state["plan"]["sub_questions"]:
            if sq["id"] in done or over:
                continue
            out = await research.ainvoke(
                {
                    "run_id": state["run_id"],
                    "target": state["target"],
                    "target_names": state["target_names"],
                    "sub_question": sq,
                    "window": state["window"],
                    "forms": state["forms"],
                    "max_rounds": max_rounds,
                    "max_tokens": state.get("token_cap") or budget.max_tokens,
                    "suppressed": state.get("suppressed", []),
                    "collisions": state.get("collisions", []),
                    "collision_ciks": state.get("collision_ciks", []),
                    "round": 1,
                    "query": sq["queries"][0],
                    "seen_keys": seen_keys,
                    "tokens": tokens,
                }
            )
            tokens = out.get("tokens", tokens)
            seen_keys = out.get("seen_keys", seen_keys)
            new = out.get("findings", [])
            findings += new
            done.append(sq["id"])
            drops = [d for r in out.get("rounds", []) for d in r.get("drops", [])]
            cap = state.get("token_cap") or budget.max_tokens
            over = out.get("status") == "budget_exceeded" or tokens >= cap
            if over and out.get("status") != "budget_exceeded":
                budget.tokens_exceeded(tokens, run_id=state["run_id"])
            results.append(
                {
                    "sub_question": sq,
                    "status": out.get("status"),
                    "rounds": len(out.get("rounds", [])),
                    "queries": out.get("queries_tried", []),
                    "findings": len(new),
                    "roles": [f["target_role"] for f in new],
                    "companies": sorted({f["exposed_company"] for f in new}),
                    "unresolved": sum(1 for f in new if f["exposed_status"] == "unresolved"),
                    "correction_drops": sum(1 for d in drops if d["reason"] == "memory_correction"),
                    "correction_keys": _count_keys(drops),
                    "checked": False,
                }
            )
        return {
            "research": results,
            "findings": findings,
            "seen_keys": seen_keys,
            "tokens": tokens,
            "done_sq": done,
            "budget_exceeded": over,
        }

    # CAPMAP:F2:start
    async def check_plan(state: RunState) -> dict[str, Any]:
        """Code checks first. The LLM judge only runs when no code trigger fired."""
        if state.get("mode") == "single_shot" or state.get("budget_exceeded"):
            return {"triggers": []}
        if not budget.can_revise(state.get("revisions", 0), run_id=state["run_id"]):
            return {"triggers": [], "research": [{**r, "checked": True} for r in state.get("research", [])]}
        plan = state["plan"]["sub_questions"]
        pending = sum(1 for sq in plan if sq["id"] not in state.get("done_sq", []))
        triggers = code_triggers(
            plan, state.get("research", []), tokens=state.get("tokens", 0), budget=budget, pending=pending
        )
        tokens = state.get("tokens", 0)
        if not triggers:
            try:
                res = await deps.llm.structured(
                    "judge",
                    [
                        {"role": "system", "content": prompts.SYSTEM_JUDGE},
                        {
                            "role": "user",
                            "content": prompts.judge_user(state["question"], plan, _brief(state.get("research", []))),
                        },
                    ],
                    Judge,
                    run_id=state["run_id"],
                )
                tokens += res.tokens
                if res.value.revise:
                    triggers = [{"type": "judge", "sub_question_id": None, "detail": res.value.reason}]
            except LlmError as e:
                log.warning("judge failed", extra={"kind": e.kind})
                tokens += e.tokens
        return {
            "triggers": triggers,
            "tokens": tokens,
            "research": [{**r, "checked": True} for r in state.get("research", [])],
        }

    def after_check(state: RunState) -> Literal["revise_plan", "synthesize"]:
        return "revise_plan" if state.get("triggers") else "synthesize"

    async def revise_plan(state: RunState) -> dict[str, Any]:
        before = state["plan"]["sub_questions"]
        rev_no = state.get("revisions", 0) + 1
        tried = sorted({q for r in state.get("research", []) for q in r.get("queries", [])})
        triggers = state.get("triggers", [])
        try:
            res = await deps.llm.structured(
                "revise",
                [
                    {"role": "system", "content": prompts.SYSTEM_REVISE},
                    {
                        "role": "user",
                        "content": prompts.revise_user(
                            state["question"], before, triggers, tried, _brief(state.get("research", []))
                        ),
                    },
                ],
                Revision,
                run_id=state["run_id"],
            )
        except LlmError as e:
            return {
                "triggers": [],
                "revisions": rev_no,
                "tokens": state.get("tokens", 0) + e.tokens,
                "errors": [*state.get("errors", []), f"revise:{e.kind}"],
            }
        tokens = state.get("tokens", 0) + res.tokens
        # Code clamps the revision: caps, fresh ids, only queries that pass check_query and were not tried.
        room = max(0, s.max_subquestions - sum(1 for sq in before if sq["id"] not in state.get("done_sq", [])))
        new_sqs: list[dict[str, Any]] = []
        # At most 2 new sub-questions per revision: a live Corning run grew to 12 sub-questions and 121k tokens.
        for i, sq in enumerate(res.value.sub_questions[: max(1, min(room, 2))]):
            qs = [q for q in (check_query(x, tried) for x in sq.queries) if q]
            if qs:
                new_sqs.append(sq.model_copy(update={"id": f"r{rev_no}s{i + 1}", "queries": qs}).model_dump())
        after = [sq for sq in before if sq["id"] in state.get("done_sq", [])] + new_sqs
        deps.revisions.record(
            state["run_id"], rev_no, primary_trigger(triggers), triggers, before, after, res.value.rationale
        )
        return {"plan": {"sub_questions": after}, "revisions": rev_no, "triggers": [], "tokens": tokens}

    def after_revise(state: RunState) -> Literal["research", "synthesize"]:
        pending = [sq for sq in state["plan"]["sub_questions"] if sq["id"] not in state.get("done_sq", [])]
        return "research" if pending else "synthesize"

    # CAPMAP:F2:end

    async def synthesize(state: RunState) -> dict[str, Any]:
        # Built ONLY from verified findings. No LLM here, so nothing unverified can be added.
        findings = state.get("findings", [])
        companies = sorted({f["exposed_company"] for f in findings})
        roles: dict[str, int] = {}
        for f in findings:
            roles[f["target_role"]] = roles.get(f["target_role"], 0) + 1
        target = state["target"]["title"]
        if findings:
            summary = (
                f"{len(companies)} {'company' if len(companies) == 1 else 'companies'} disclosed a link to "
                f"{target} "
                f"in filings from {state['window'][0]} to {state['window'][1]}: "
                + ", ".join(f"{n} as {r}" for r, n in sorted(roles.items()))
                + ". Every finding below is a quote checked against the filing text."
            )
        else:
            summary = f"No verified disclosures linking US filers to {target} were found in this window."
        return {"report": {"summary": summary, "companies": companies, "n_findings": len(findings)}}

    async def persist_draft(state: RunState) -> dict[str, Any]:
        # Writer role: here, finalize, and the approval endpoint only. G4.
        meta = {
            "plan": state["plan"],
            "original_plan": state.get("original_plan"),
            "revisions": state.get("revisions", 0),
            "budget_exceeded": state.get("budget_exceeded", False),
            "source": state.get("plan_source"),
            "research": state.get("research", []),
            "tokens": state.get("tokens", 0),
            "errors": state.get("errors", []),
            "memory": memory_used(state),
        }
        report_id = deps.store.save(
            state["run_id"], state["target"], state["report"]["summary"], state.get("findings", []), meta
        )
        return {"report_id": report_id}

    # CAPMAP:F4:start
    async def budget_gate(state: RunState) -> dict[str, Any]:
        """Gate 2: if the plan's estimate is over the run budget, a human decides before research starts."""
        if state.get("mode") == "single_shot":
            return {}
        n = len(state["plan"]["sub_questions"])
        estimate = budget.estimate(n, s.max_rounds)
        if estimate <= budget.max_tokens:
            return {}
        answer = interrupt({"kind": "budget", "estimate": estimate, "cap": budget.max_tokens, "sub_questions": n})
        decision = _clean_decision(answer, allowed_ids=set(), run_id=state["run_id"])
        if decision["decision"] != "approve":
            return {"final_status": "rejected", "decision": decision}
        return {"token_cap": int(estimate * 1.2), "decision": decision}

    def after_budget_gate(state: RunState) -> Literal["research", "__end__"]:
        return "__end__" if state.get("final_status") == "rejected" else "research"

    async def approval_gate(state: RunState) -> dict[str, Any]:
        """Gate 1: a finished report is a draft until a human approves it. The run pauses here; the
        resume value comes only from the authenticated approval endpoint."""
        if state.get("publish_gate") is False:
            return {"decision": {"decision": "none"}}
        ids = deps.store.finding_ids(state["report_id"])
        answer = interrupt(
            {
                "kind": "publish",
                "report_id": state["report_id"],
                "n_findings": len(ids),
                "budget_exceeded": state.get("budget_exceeded", False),
            }
        )
        return {"decision": _clean_decision(answer, allowed_ids=set(ids), run_id=state["run_id"])}

    async def finalize(state: RunState) -> dict[str, Any]:
        d = state.get("decision") or {}
        if d.get("decision") not in ("approve", "reject"):
            return {"final_status": "budget_exceeded" if state.get("budget_exceeded") else "done"}
        status = deps.store.finalize(state["report_id"], d["decision"], d.get("exclude", []))
        return {"final_status": status}

    # CAPMAP:F4:end

    g = StateGraph(RunState)
    g.add_node("intake", intake)
    g.add_node("plan", plan)
    g.add_node("research", run_research)
    g.add_node("check_plan", check_plan)
    g.add_node("revise_plan", revise_plan)
    g.add_node("synthesize", synthesize)
    g.add_node("persist_draft", persist_draft)
    g.add_node("budget_gate", budget_gate)
    g.add_node("approval_gate", approval_gate)
    g.add_node("finalize", finalize)
    g.add_edge(START, "intake")
    g.add_node("load_memory", load_memory)
    g.add_edge("intake", "load_memory")
    g.add_edge("load_memory", "plan")
    g.add_edge("plan", "budget_gate")
    g.add_conditional_edges("budget_gate", after_budget_gate, ["research", END])
    g.add_edge("research", "check_plan")
    g.add_conditional_edges("check_plan", after_check, ["revise_plan", "synthesize"])
    g.add_conditional_edges("revise_plan", after_revise, ["research", "synthesize"])
    g.add_edge("synthesize", "persist_draft")
    g.add_edge("persist_draft", "approval_gate")
    g.add_edge("approval_gate", "finalize")
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer)


def _brief(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What the judge and reviser see about each sub-question. No filing text: only our own summaries."""
    return [
        {
            "id": r["sub_question"]["id"],
            "relationship_type": r["sub_question"]["relationship_type"],
            "status": r.get("status"),
            "rounds": r.get("rounds"),
            "queries": r.get("queries"),
            "verified_findings": r.get("findings"),
            "roles_found": sorted(set(r.get("roles", []))),
            "companies": r.get("companies", [])[:10],
        }
        for r in results
    ]


def memory_used(state: RunState) -> dict[str, Any]:
    """For the "Used memory" badge: what was recalled, and which corrections actually suppressed a finding."""
    mem = state.get("memory") or {}
    fired: dict[str, int] = {}
    for r in state.get("research", []):
        for key, n in (r.get("correction_keys") or {}).items():
            fired[key] = fired.get(key, 0) + n
    corrections = []
    for c in mem.get("corrections", []):
        corrections.append(
            {
                "id": c["id"],
                "counterparty": c["counterparty"],
                "relationship_type": c["relationship_type"],
                "verdict": c["verdict"],
                "created_at": c["created_at"],
                "suppressed": fired.get(c["counterparty_key"], 0) if c["verdict"] == "wrong" else 0,
            }
        )
    return {
        "applied_memory_ids": mem.get("applied_memory_ids", {}),
        "corrections": corrections,
        "reports": [
            {"id": r["id"], "created_at": r["created_at"], "status": r["status"], "n_findings": r["n_findings"]}
            for r in mem.get("reports", [])
        ],
        "watchlist": mem.get("watchlist"),
    }


def _count_keys(drops: list[dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for d in drops:
        if d["reason"] == "memory_correction" and d.get("memory_key"):
            out[d["memory_key"]] = out.get(d["memory_key"], 0) + 1
    return out


def _clean_decision(answer: Any, *, allowed_ids: set[str], run_id: str) -> dict[str, Any]:
    """The resume value is checked by code: decision must be approve/reject, excluded ids must be findings
    of this report. Anything else counts as a rejection and is logged (G4)."""
    if not isinstance(answer, dict) or answer.get("decision") not in ("approve", "reject"):
        events.record("G4", "bad_resume_value", run_id=run_id, raw_input=str(answer)[:500])
        return {"decision": "reject", "exclude": [], "note": "invalid decision payload"}
    exclude = [str(x) for x in answer.get("exclude", []) if str(x) in allowed_ids]
    return {"decision": answer["decision"], "exclude": exclude, "actor": str(answer.get("actor", ""))[:40]}
