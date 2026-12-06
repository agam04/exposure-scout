"""F2: every code trigger, the judge fallback, revision cap; G5: budget stop and IP limit."""

from __future__ import annotations

from typing import Any

import pytest

from scout.agent.deps import Deps, MemoryRecorder, MemoryRevisions
from scout.agent.graph import build_graph
from scout.agent.planning import code_triggers
from scout.agent.store import MemoryStore
from scout.config import Settings
from scout.edgar.client import SecClient
from scout.edgar.companies import CompanyIndex
from scout.edgar.fetch import NoCache
from scout.guardrails import events
from scout.guardrails.budget import BudgetGuard, IpRateLimiter
from tests.fakes import ScriptedLLM, sec_transport
from tests.test_research import GSI_CAND, GSI_DOC, TSMC, search

B = BudgetGuard(max_tokens=1000, max_rounds=3, max_subquestions=4, max_revisions=2)
SQ = {"id": "sq1", "relationship_type": "supplier", "queries": ['"TSMC"'], "hypothesis": "h", "expected_evidence": "e"}


def res(**kw: Any) -> dict[str, Any]:
    return {
        "sub_question": SQ,
        "rounds": 2,
        "queries": ['"TSMC"'],
        "roles": [],
        "unresolved": 0,
        "correction_drops": 0,
        **kw,
    }


def types(ts: list[dict[str, Any]]) -> list[str]:
    return [t["type"] for t in ts]


def test_zero_findings_trigger() -> None:
    assert types(code_triggers([SQ], [res()], tokens=0, budget=B)) == ["zero_findings"]


def test_relationship_flipped_trigger() -> None:
    t = code_triggers([SQ], [res(roles=["competitor"])], tokens=0, budget=B)
    assert types(t) == ["relationship_flipped"] and "competitor" in t[0]["detail"]


def test_no_trigger_when_evidence_matches() -> None:
    assert code_triggers([SQ], [res(roles=["supplier", "competitor"])], tokens=0, budget=B) == []


def test_unresolved_company_trigger() -> None:
    assert types(code_triggers([SQ], [res(roles=["supplier"], unresolved=1)], tokens=0, budget=B)) == [
        "unresolved_company"
    ]


def test_contradicts_memory_trigger_ranks_first() -> None:
    t = code_triggers([SQ], [res(correction_drops=1)], tokens=0, budget=B)
    assert types(t) == ["contradicts_memory", "zero_findings"]


def test_budget_near_trigger_only_with_pending_work() -> None:
    assert "budget_near" in types(code_triggers([SQ], [res(roles=["supplier"])], tokens=900, budget=B, pending=1))
    assert code_triggers([SQ], [res(roles=["supplier"])], tokens=900, budget=B, pending=0) == []


def test_checked_results_do_not_retrigger() -> None:
    assert code_triggers([SQ], [res(checked=True)], tokens=0, budget=B) == []


def test_budget_guard_and_ip_limiter() -> None:
    sink = events.LogOnlySink()
    events.set_default_sink(sink)
    assert not B.tokens_exceeded(999) and B.tokens_exceeded(1000)
    assert B.can_revise(1) and not B.can_revise(2)
    assert B.estimate(2, 3) == 2 * 3 * 9_000
    lim = IpRateLimiter(per_minute=2)
    assert lim.allow("1.2.3.4", now=0) and lim.allow("1.2.3.4", now=1) and not lim.allow("1.2.3.4", now=2)
    assert lim.allow("5.6.7.8", now=2) and lim.allow("1.2.3.4", now=61)
    assert {e["action"] for e in sink.events} >= {"budget_exceeded", "revision_cap", "rate_limited"}


# ---- full graph with a scripted LLM ----------------------------------------------------------------

S = Settings(
    sec_user_agent="t t@example.com", scout_env="test", max_revisions=2, max_tokens_per_run=150_000, _env_file=None
)  # type: ignore[call-arg]


def deps(llm: ScriptedLLM, **kw: Any) -> tuple[Deps, MemoryRevisions, MemoryStore]:
    revs, store = MemoryRevisions(), MemoryStore()
    sec = SecClient(kw.pop("settings", S), transport=sec_transport(search, {"gsit.htm": GSI_DOC}))
    d = Deps(
        settings=kw.get("s", S),
        sec=sec,
        llm=llm,
        companies=CompanyIndex([]),
        cache=NoCache(),
        recorder=MemoryRecorder(),
        revisions=revs,
        store=store,
    )
    return d, revs, store


def start(mode: str = "agent") -> dict[str, Any]:
    return {
        "run_id": "00000000-0000-0000-0000-000000000002",
        "question": "Which US companies depend on TSMC?",
        "target": TSMC,
        "window": ["2024-01-01", "2026-11-30"],
        "forms": ["10-K"],
        "mode": mode,
        "publish_gate": False,  # these tests stop before the human gate; tests/test_approval.py covers it
    }


PLAN = {"sub_questions": [{**SQ, "queries": ['"TSMC" foundry']}]}
GIVE_UP = {"decision": "give_up", "reason": "nothing found"}
CAND = {**GSI_CAND}


@pytest.mark.anyio
async def test_zero_findings_triggers_a_real_revision_that_then_finds_evidence() -> None:
    llm = ScriptedLLM(
        {
            "plan": [PLAN],
            # sq1: one round, nothing; revised sub-question: finds GSI, then enough.
            "grade": [GIVE_UP, {"decision": "enough", "reason": "direct statement"}],
            "extract": [{"candidates": [CAND]}],
            "revise": [
                {
                    "rationale": "ticker-style name found nothing; use the legal name",
                    "sub_questions": [{**SQ, "id": "x", "queries": ['"Taiwan Semiconductor"']}],
                }
            ],
            "judge": [{"revise": False, "reason": "fine"}],
        }
    )
    d, revs, store = deps(llm)
    out = await build_graph(d).ainvoke(start())
    assert out["revisions"] == 1 and len(revs.rows) == 1
    r = revs.rows[0]
    assert r["trigger"] == "zero_findings" and r["after"][-1]["queries"] == ['"Taiwan Semiconductor"']
    assert [sq["id"] for sq in r["before"]] == ["sq1"] and r["after"][-1]["id"] == "r1s1"
    assert len(out["findings"]) == 1 and store.saved[0]["meta"]["revisions"] == 1
    assert out["original_plan"]["sub_questions"][0]["queries"] == ['"TSMC" foundry']


@pytest.mark.anyio
async def test_revision_cap_is_enforced() -> None:
    revise = [{"rationale": f"try {i}", "sub_questions": [{**SQ, "queries": [f'"TSMC" v{i}']}]} for i in range(5)]
    llm = ScriptedLLM({"plan": [PLAN], "grade": [GIVE_UP] * 10, "revise": revise})
    d, revs, _ = deps(llm)
    out = await build_graph(d).ainvoke(start())
    assert out["revisions"] == 2 and len(revs.rows) == 2  # max_revisions=2


@pytest.mark.anyio
async def test_revised_query_that_repeats_is_dropped_by_code() -> None:
    llm = ScriptedLLM(
        {
            "plan": [PLAN],
            "grade": [GIVE_UP] * 5,
            "revise": [{"rationale": "same again", "sub_questions": [{**SQ, "queries": ['"TSMC" foundry']}]}],
        }
    )
    d, revs, _ = deps(llm)
    out = await build_graph(d).ainvoke(start())
    assert revs.rows[0]["after"] == revs.rows[0]["before"]  # nothing new survived check_query
    assert out["revisions"] == 1


@pytest.mark.anyio
async def test_single_shot_has_one_round_and_no_revision() -> None:
    llm = ScriptedLLM({"extract": [{"candidates": []}]})
    d, revs, _ = deps(llm)
    out = await build_graph(d).ainvoke(start("single_shot"))
    assert out["research"][0]["rounds"] == 1 and revs.rows == [] and not any(n == "plan" for n, _ in llm.seen)


@pytest.mark.anyio
async def test_budget_exceeded_stops_research() -> None:
    # Estimate 2 sq x 2 rounds x 9k = 36k fits under the 40k cap, so Gate 2 does not fire; actual use does not:
    # plan (20k) + sq1 grade (20k) reaches the cap, so sq2 never starts.
    tiny = Settings(
        sec_user_agent="t t@example.com", scout_env="test", max_tokens_per_run=40_000, max_rounds=2, _env_file=None
    )  # type: ignore[call-arg]
    llm = ScriptedLLM(
        {"plan": [{"sub_questions": [SQ, {**SQ, "id": "sq2"}]}], "grade": [GIVE_UP] * 5}, tokens_per_call=20_000
    )
    d, revs, store = deps(llm, s=tiny, settings=tiny)
    out = await build_graph(d).ainvoke(start())
    assert out["budget_exceeded"] is True
    assert len(out["research"]) == 1  # sq2 never started
    assert store.saved[0]["meta"]["budget_exceeded"] is True and revs.rows == []
