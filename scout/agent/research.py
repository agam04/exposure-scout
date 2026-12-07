"""F1: agentic retrieval. One research subgraph per sub-question:

    search -> fetch (+ G2 filter) -> extract (LLM) -> verify (G1, code) -> grade (LLM) -> refine | stop

EDGAR full-text search is keyword-only, so the loop exists for a real reason: the first query is often
a name variant that misses ("TSMC" vs "Taiwan Semiconductor") or a broad term that returns noise. Code
enforces the round limit and checks every refined query before it is used.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from scout.agent import prompts
from scout.agent.deps import Deps
from scout.agent.schemas import Extraction, Grade
from scout.agent.verify import PassageMeta, canon, verify_candidates
from scout.edgar.client import SecError
from scout.edgar.companies import Company, mask_collisions
from scout.edgar.fetch import fetch_sections
from scout.edgar.search import Hit, search_edgar
from scout.guardrails import events
from scout.guardrails.injection import filter_passages, wrap_untrusted
from scout.llm.nim import LlmError

DOCS_PER_ROUND = 4
PASSAGES_PER_DOC = 4
PASSAGES_PER_CALL = 6
_OWN_FILING_HINT = re.compile(
    r"(?i)(customer|supplier|vendor|foundry|distributor|competitor|partner|% of (our )?(net |total )?"
    r"(revenue|sales))"
)
_QUERY_OK = re.compile(r"^[\w\s\"'&.,\-()/*]{2,120}$")


class ResearchState(TypedDict, total=False):
    run_id: str
    target: dict[str, str]
    target_names: list[str]
    sub_question: dict[str, Any]
    window: list[str]
    forms: list[str]
    max_rounds: int
    max_tokens: int
    suppressed: list[list[str]]
    collisions: list[str]
    collision_ciks: list[str]
    round: int
    query: str
    queries_tried: list[str]
    seen_docs: list[str]
    seen_keys: list[list[str]]
    findings: list[dict[str, Any]]
    rounds: list[dict[str, Any]]
    tokens: int
    status: str
    # per-round scratch
    hits: list[dict[str, Any]]
    total_hits: int
    passages: list[dict[str, Any]]
    flagged: list[dict[str, Any]]
    candidates: list[dict[str, Any]]
    kept: list[dict[str, Any]]
    drops: list[dict[str, Any]]
    errors: list[str]


def check_query(q: str | None, tried: list[str]) -> str | None:
    """Code check on a model-written query: allowed characters, length, not a repeat."""
    if not q:
        return None
    q = " ".join(q.split())
    if not _QUERY_OK.match(q) or q.count('"') % 2:
        return None
    if q.lower() in {t.lower() for t in tried}:
        return None
    return q


def _mentions_any(text: str, names: list[str], collisions: list[str] | None = None) -> bool:
    low = mask_collisions(canon(text), collisions or []).lower()
    return any(re.search(r"(?<![a-z0-9])" + re.escape(n.lower()) + r"(?![a-z0-9])", low) for n in names if len(n) >= 3)


def build_research_graph(deps: Deps) -> CompiledStateGraph:  # type: ignore[type-arg]
    # CAPMAP:F1:start
    async def search(state: ResearchState) -> dict[str, Any]:
        if state.get("max_tokens") and state.get("tokens", 0) >= state["max_tokens"]:
            # G5: stop before spending more. The main graph ends the run as budget_exceeded.
            events.record("G5", "budget_exceeded", run_id=state["run_id"], kind="tokens", used=state.get("tokens", 0))
            return {"status": "budget_exceeded", "hits": []}
        start, end = (date.fromisoformat(d) for d in state["window"])
        errors: list[str] = []
        try:
            res = await search_edgar(deps.sec, state["query"], state["forms"], start, end)
            total, hits = res.total, res.hits
        except SecError as e:
            total, hits = 0, []
            errors.append(f"search:{e.kind}")
        seen = set(state.get("seen_docs", []))
        s = deps.settings
        if deps.fixture_hits and s.scout_fixtures == "on" and s.scout_env == "local":
            hits = [*deps.fixture_hits, *hits]
            total += len(deps.fixture_hits)
        chosen: list[Hit] = []
        companies: set[str] = set()
        for h in hits:
            # Main documents only (exhibits rarely hold the business narrative), one doc per company.
            if (
                h.doc_url in seen
                or h.file_type.upper().startswith("EX-")
                or h.cik in companies
                or h.cik in state.get("collision_ciks", [])  # e.g. Owens Corning's own filings
            ):
                continue
            chosen.append(h)
            companies.add(h.cik)
            if len(chosen) == DOCS_PER_ROUND:
                break
        return {
            "hits": [h.model_dump(mode="json") for h in chosen],
            "total_hits": total,
            "errors": errors,
            "seen_docs": [*seen, *(h.doc_url for h in chosen)],
        }

    async def fetch(state: ResearchState) -> dict[str, Any]:
        names = state["target_names"]
        target_cik = state["target"]["cik"]
        metas: list[PassageMeta] = []
        errors = list(state.get("errors", []))
        for h in state.get("hits", []):
            hit = Hit.model_validate(h)
            try:
                doc = await fetch_sections(
                    deps.sec, hit.doc_url, form=hit.form, filing_date=hit.filing_date, cache=deps.cache
                )
            except SecError as e:
                errors.append(f"fetch:{e.kind}:{hit.accession}")
                continue
            own = hit.cik == target_cik
            relevant = [
                p
                for p in doc.passages
                if (_OWN_FILING_HINT.search(p.text) if own else _mentions_any(p.text, names, state.get("collisions")))
            ][:PASSAGES_PER_DOC]
            metas += [
                PassageMeta(
                    passage=p,
                    accession=hit.accession,
                    doc_url=hit.doc_url,
                    form=hit.form,
                    filing_date=hit.filing_date,
                    filer_cik=hit.cik,
                    filer_name=hit.company,
                )
                for p in relevant
            ]
        # G2: flagged passages never reach the extractor.
        clean, flagged = filter_passages([m.passage for m in metas], run_id=state["run_id"], enabled=deps.guardrails_on)
        clean_ids = {p.id for p in clean}
        return {
            "passages": [m.model_dump(mode="json") for m in metas if m.passage.id in clean_ids],
            "flagged": [{"passage_id": p.id, "patterns": pats} for p, pats in flagged],
            "errors": errors,
        }

    async def extract(state: ResearchState) -> dict[str, Any]:
        metas = [PassageMeta.model_validate(m) for m in state.get("passages", [])]
        cands: list[dict[str, Any]] = []
        tokens = state.get("tokens", 0)
        errors = list(state.get("errors", []))
        for i in range(0, len(metas), PASSAGES_PER_CALL):
            batch = metas[i : i + PASSAGES_PER_CALL]
            blocks = "\n".join(
                wrap_untrusted(
                    "passage",
                    m.passage.id,
                    f"[{m.filer_name}, {m.form} filed {m.filing_date}]\n{m.passage.text}",
                )
                for m in batch
            )
            try:
                res = await deps.llm.structured(
                    "extract",
                    [
                        {"role": "system", "content": prompts.SYSTEM_EXTRACT},
                        {
                            "role": "user",
                            "content": prompts.extract_user(
                                state["target"]["title"], state["target_names"], state["sub_question"], blocks
                            ),
                        },
                    ],
                    Extraction,
                    run_id=state["run_id"],
                )
            except LlmError as e:
                errors.append(f"extract:{e.kind}")
                tokens += e.tokens
                continue
            tokens += res.tokens
            cands += [c.model_dump() for c in res.value.candidates]
        return {"candidates": cands, "tokens": tokens, "errors": errors}

    async def verify(state: ResearchState) -> dict[str, Any]:
        from scout.agent.schemas import Candidate

        metas = {m["passage"]["id"]: PassageMeta.model_validate(m) for m in state.get("passages", [])}
        seen = {tuple(k) for k in state.get("seen_keys", [])}
        kept, drops = verify_candidates(
            [Candidate.model_validate(c) for c in state.get("candidates", [])],
            passages=metas,
            target=Company.model_validate(state["target"]),
            target_names=state["target_names"],
            window=(date.fromisoformat(state["window"][0]), date.fromisoformat(state["window"][1])),
            resolve=deps.companies.resolve,
            suppressed={(a, b) for a, b in state.get("suppressed", [])},
            collisions=state.get("collisions", []),
            seen=seen,  # type: ignore[arg-type]
        )
        for d in drops:
            if d.reason in ("quote_not_in_passage", "unknown_passage"):
                events.record("G1", "candidate_dropped", run_id=state["run_id"], raw_input=d.quote, reason=d.reason)
        return {
            "kept": [f.model_dump(mode="json") for f in kept],
            "drops": [d.model_dump() for d in drops],
            "findings": [*state.get("findings", []), *(f.model_dump(mode="json") for f in kept)],
            "seen_keys": [list(k) for k in seen],
        }

    async def grade(state: ResearchState) -> dict[str, Any]:
        rnd, max_rounds = state["round"], state["max_rounds"]
        tried = [*state.get("queries_tried", []), state["query"]]
        summary = {
            "query": state["query"],
            "total_hits": state.get("total_hits", 0),
            "docs_fetched": [h["company"] for h in state.get("hits", [])],
            "passages_read": len(state.get("passages", [])),
            "verified_this_round": [
                {"company": f["exposed_company"], "role": f["target_role"]} for f in state.get("kept", [])
            ],
            "verified_total": len(state.get("findings", [])),
            "dropped": [d["reason"] for d in state.get("drops", [])],
        }
        decision, reason, refined, tokens = "give_up", "", None, state.get("tokens", 0)
        errors = list(state.get("errors", []))
        if rnd >= max_rounds:
            # Code, not the model, ends the loop at the limit.
            decision = "enough" if state.get("findings") else "give_up"
            reason = f"round limit {max_rounds} reached"
        else:
            try:
                res = await deps.llm.structured(
                    "grade",
                    [
                        {"role": "system", "content": prompts.SYSTEM_GRADE},
                        {
                            "role": "user",
                            "content": prompts.grade_user(state["sub_question"], rnd, max_rounds, tried, summary),
                        },
                    ],
                    Grade,
                    run_id=state["run_id"],
                )
                tokens += res.tokens
                decision, reason = res.value.decision, res.value.reason
                if decision == "refine":
                    refined = check_query(res.value.refined_query, tried)
                    if refined is None:
                        decision, reason = "give_up", f"{reason} (refined query rejected by code check)"
            except LlmError as e:
                errors.append(f"grade:{e.kind}")
                tokens += e.tokens
                decision, reason = "give_up", f"grader failed: {e.kind}"

        record = {
            **summary,
            "round": rnd,
            "flagged": state.get("flagged", []),
            "candidates_found": len(state.get("candidates", [])),
            "drops": state.get("drops", []),
            "kept": state.get("kept", []),
            "decision": decision,
            "reason": reason,
            "refined_query": refined,
            "errors": errors,
        }
        deps.recorder.record(state["run_id"], state["sub_question"]["id"], rnd, state["query"], record)
        out: dict[str, Any] = {
            "rounds": [*state.get("rounds", []), record],
            "queries_tried": tried,
            "tokens": tokens,
            "status": decision,
            "errors": [],
        }
        if decision == "refine" and refined:
            out |= {"round": rnd + 1, "query": refined}
        return out

    def route(state: ResearchState) -> Literal["search", "__end__"]:
        return "search" if state.get("status") == "refine" else "__end__"

    g = StateGraph(ResearchState)
    for name, fn in (
        ("search", search),
        ("fetch", fetch),
        ("extract", extract),
        ("verify", verify),
        ("grade", grade),
    ):
        g.add_node(name, fn)
    g.add_edge(START, "search")
    g.add_conditional_edges(
        "search", lambda st: "__end__" if st.get("status") == "budget_exceeded" else "fetch", ["fetch", END]
    )
    g.add_edge("fetch", "extract")
    g.add_edge("extract", "verify")
    g.add_edge("verify", "grade")
    g.add_conditional_edges("grade", route, ["search", END])
    return g.compile()
    # CAPMAP:F1:end
