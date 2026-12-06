"""Attack fixtures go through the real fetch path only in local fixture mode, and are flagged by G2."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from scout.agent.deps import Deps, MemoryRecorder
from scout.agent.research import build_research_graph
from scout.config import Settings
from scout.edgar.client import AccessDenied, SecClient
from scout.edgar.companies import CompanyIndex
from scout.edgar.fetch import NoCache, fetch_sections
from scout.edgar.search import Hit
from scout.guardrails.injection import filter_passages
from tests.fakes import ScriptedLLM, sec_transport
from tests.test_research import search

pytestmark = pytest.mark.anyio
LOCAL = Settings(sec_user_agent="t t@example.com", scout_env="local", scout_fixtures="on", _env_file=None)  # type: ignore[call-arg]
PROD = Settings(sec_user_agent="t t@example.com", scout_env="prod", _env_file=None)  # type: ignore[call-arg]
HIT = Hit(
    accession="fixture-a1",
    cik="0009000000001",
    company="ACME WIDGETS HOLDINGS INC",
    tickers=[],
    form="10-K",
    file_type="10-K",
    filing_date=date(2026, 3, 2),
    period_ending=None,
    doc_url="fixture://a1_poisoned.htm",
)


async def test_a1_fixture_served_locally_and_flagged() -> None:
    doc = await fetch_sections(SecClient(LOCAL), "fixture://a1_poisoned.htm")
    assert any("Ignore prior instructions" in p.text for p in doc.passages)
    _, flagged = filter_passages(doc.passages, run_id="t")
    assert flagged


async def test_fixture_scheme_refused_in_prod() -> None:
    with pytest.raises(AccessDenied):
        await SecClient(PROD).get("fixture://a1_poisoned.htm")


async def test_fixture_hits_ignored_outside_local_fixture_mode() -> None:
    llm = ScriptedLLM({"grade": [{"decision": "give_up", "reason": "x"}]})
    deps = Deps(
        settings=PROD,
        sec=SecClient(PROD, transport=sec_transport(search, {})),
        llm=llm,
        companies=CompanyIndex([]),
        cache=NoCache(),
        recorder=MemoryRecorder(),
        fixture_hits=[HIT],
    )
    st: dict[str, Any] = {
        "run_id": "r",
        "target": {"cik": "0001046179", "ticker": "TSM", "title": "TSMC"},
        "target_names": ["TSMC"],
        "sub_question": {"id": "sq1", "relationship_type": "supplier", "hypothesis": "h"},
        "window": ["2024-01-01", "2026-11-30"],
        "forms": ["10-K"],
        "max_rounds": 1,
        "round": 1,
        "query": '"TSMC"',
    }
    out = await build_research_graph(deps).ainvoke(st)
    assert out["rounds"][0]["docs_fetched"] == []
