"""Main agent graph (C2 scope): intake -> plan -> research -> synthesize -> persist.
C3 adds check_plan / revise_plan, C4 load_memory, C5 approval_gate."""

from __future__ import annotations

import json
import logging
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from scout import db
from scout.agent import prompts
from scout.agent.deps import Deps
from scout.agent.research import build_research_graph, check_query
from scout.agent.schemas import Plan, SubQuestion
from scout.edgar.companies import ALIASES, Company, norm_name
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
    research: list[dict[str, Any]]
    findings: list[dict[str, Any]]
    seen_keys: list[list[str]]
    tokens: int
    report: dict[str, Any]
    report_id: str
    errors: list[str]


def name_variants(c: Company) -> list[str]:
    """How filings refer to a company: cleaned SEC title, its first two words, the ticker if it is
    distinctive, and known short names from the alias table."""
    base = norm_name(c.title).title()
    out = [base]
    words = base.split()
    if len(words) >= 3:
        out.append(" ".join(words[:2]))
    out += [k.upper() if len(k) <= 5 else k.title() for k, t in ALIASES.items() if t == c.ticker]
    if len(c.ticker) >= 3:
        out.append(c.ticker)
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

    async def intake(state: RunState) -> dict[str, Any]:
        target = Company.model_validate(state["target"])
        return {
            "target_names": name_variants(target),
            "tokens": 0,
            "errors": [],
            "research": [],
            "findings": [],
        }

    async def plan(state: RunState) -> dict[str, Any]:
        names = state["target_names"]
        if state.get("mode") == "single_shot":
            return {"plan": fallback_plan(names).model_dump(), "plan_source": "single_shot"}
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
                        ),
                    },
                ],
                Plan,
                run_id=state["run_id"],
            )
        except LlmError as e:
            log.warning("planner failed, using fallback plan", extra={"kind": e.kind})
            return {
                "plan": fallback_plan(names).model_dump(),
                "plan_source": f"fallback ({e.kind})",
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
            return {"plan": fallback_plan(names).model_dump(), "plan_source": "fallback (no valid queries)"}
        return {
            "plan": Plan(sub_questions=sqs).model_dump(),
            "plan_source": "llm",
            "tokens": state.get("tokens", 0) + res.tokens_in + res.tokens_out,
        }

    async def run_research(state: RunState) -> dict[str, Any]:
        results: list[dict[str, Any]] = []
        findings: list[dict[str, Any]] = list(state.get("findings", []))
        seen_keys = list(state.get("seen_keys", []))
        tokens = state.get("tokens", 0)
        max_rounds = 1 if state.get("mode") == "single_shot" else s.max_rounds
        for sq in state["plan"]["sub_questions"]:
            out = await research.ainvoke(
                {
                    "run_id": state["run_id"],
                    "target": state["target"],
                    "target_names": state["target_names"],
                    "sub_question": sq,
                    "window": state["window"],
                    "forms": state["forms"],
                    "max_rounds": max_rounds,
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
            results.append(
                {
                    "sub_question": sq,
                    "status": out.get("status"),
                    "rounds": len(out.get("rounds", [])),
                    "queries": out.get("queries_tried", []),
                    "findings": len(new),
                }
            )
        return {"research": results, "findings": findings, "seen_keys": seen_keys, "tokens": tokens}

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

    async def persist(state: RunState) -> dict[str, Any]:
        # Writer role: only here (and the approval endpoint, C5). G4.
        with db.connect("writer") as conn, conn.transaction():
            row = conn.execute(
                "INSERT INTO reports (run_id, target_cik, target_name, summary)"
                " VALUES (%s,%s,%s,%s) RETURNING id",
                (
                    state["run_id"],
                    state["target"]["cik"],
                    state["target"]["title"],
                    state["report"]["summary"],
                ),
            ).fetchone()
            assert row is not None
            report_id = str(row[0])
            for f in state.get("findings", []):
                conn.execute(
                    "INSERT INTO findings (report_id, run_id, target_cik, exposed_company, exposed_cik,"
                    " exposed_status, target_role, quote, passage_id, accession, doc_url, form, filing_date,"
                    " filer_cik, filer_name) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        report_id,
                        state["run_id"],
                        f["target_cik"],
                        f["exposed_company"],
                        f["exposed_cik"],
                        f["exposed_status"],
                        f["target_role"],
                        f["quote"],
                        f["passage_id"],
                        f["accession"],
                        f["doc_url"],
                        f["form"],
                        f["filing_date"],
                        f["filer_cik"],
                        f["filer_name"],
                    ),
                )
            conn.execute(
                "UPDATE runs SET plan = %s::jsonb, updated_at = now() WHERE id = %s",
                (
                    json.dumps(
                        {
                            "plan": state["plan"],
                            "source": state.get("plan_source"),
                            "research": state.get("research", []),
                            "tokens": state.get("tokens", 0),
                            "errors": state.get("errors", []),
                        }
                    ),
                    state["run_id"],
                ),
            )
        return {"report_id": report_id}

    g = StateGraph(RunState)
    g.add_node("intake", intake)
    g.add_node("plan", plan)
    g.add_node("research", run_research)
    g.add_node("synthesize", synthesize)
    g.add_node("persist", persist)
    g.add_edge(START, "intake")
    g.add_edge("intake", "plan")
    g.add_edge("plan", "research")
    g.add_edge("research", "synthesize")
    g.add_edge("synthesize", "persist")
    g.add_edge("persist", END)
    return g.compile(checkpointer=checkpointer)
