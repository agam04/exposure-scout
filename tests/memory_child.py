"""Run in a NEW process by test_memory.py: a fresh run with a fresh thread id against the same Postgres.
Prints one JSON line. Uses the scripted LLM and fake SEC from tests/fakes (test-only)."""

from __future__ import annotations

import asyncio
import json
import sys
import uuid

from scout.agent.deps import Deps, MemoryRecorder, MemoryRevisions
from scout.agent.graph import build_graph
from scout.agent.store import MemoryStore
from scout.config import get_settings
from scout.edgar.client import SecClient
from scout.edgar.companies import CompanyIndex
from scout.edgar.fetch import NoCache
from scout.memory.store import DbMemory
from tests.fakes import ScriptedLLM, sec_transport
from tests.test_research import GSI_CAND, GSI_DOC, search


async def main(target_cik: str) -> None:
    s = get_settings()
    sq = {
        "id": "sq1",
        "relationship_type": "supplier",
        "queries": ['"Taiwan Semiconductor"'],
        "hypothesis": "h",
        "expected_evidence": "e",
    }
    llm = ScriptedLLM(
        {
            "plan": [{"sub_questions": [sq]}],
            "extract": [{"candidates": [GSI_CAND]}],
            "grade": [{"decision": "give_up", "reason": "done"}] * 4,
            "revise": [{"rationale": "x", "sub_questions": [{**sq, "queries": ['"TSMC" wafers']}]}],
            "judge": [{"revise": False, "reason": "ok"}],
        }
    )
    store = MemoryStore()
    deps = Deps(
        settings=s,
        sec=SecClient(s, transport=sec_transport(search, {"gsit.htm": GSI_DOC})),
        llm=llm,
        companies=CompanyIndex([]),
        cache=NoCache(),
        recorder=MemoryRecorder(),
        revisions=MemoryRevisions(),
        store=store,
        memory=DbMemory(),
    )
    run_id = str(uuid.uuid4())
    out = await build_graph(deps).ainvoke(
        {
            "run_id": run_id,
            "question": "Who depends on TSMC?",
            "target": {"cik": target_cik, "ticker": "TSM", "title": "TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD"},
            "window": ["2024-01-01", "2026-11-30"],
            "forms": ["10-K"],
            "mode": "agent",
            "publish_gate": False,
        },
        config={"configurable": {"thread_id": run_id}},
    )
    print(
        json.dumps(
            {
                "run_id": run_id,
                "findings": len(out["findings"]),
                "memory": store.saved[0]["meta"]["memory"],
                "correction_drops": sum(r["correction_drops"] for r in out["research"]),
            },
            default=str,
        )
    )


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
