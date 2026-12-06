"""Run in a NEW process by test_approval.py: resume a paused run from the Postgres checkpoint, as a
restarted container would. Prints one JSON line."""

from __future__ import annotations

import asyncio
import json
import sys

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command

from scout.agent.deps import Deps, MemoryRecorder, MemoryRevisions
from scout.agent.graph import build_graph
from scout.agent.store import DbStore
from scout.config import get_settings
from scout.db import dsn
from scout.edgar.client import SecClient
from scout.edgar.companies import CompanyIndex
from scout.edgar.fetch import NoCache
from tests.fakes import ScriptedLLM, sec_transport
from tests.test_research import search


async def main(run_id: str) -> None:
    s = get_settings()
    deps = Deps(
        settings=s,
        sec=SecClient(s, transport=sec_transport(search, {})),
        llm=ScriptedLLM({}),
        companies=CompanyIndex([]),
        cache=NoCache(),
        recorder=MemoryRecorder(),
        revisions=MemoryRevisions(),
        store=DbStore(),
    )
    async with AsyncPostgresSaver.from_conn_string(dsn("ckpt")) as saver:
        graph = build_graph(deps, checkpointer=saver)
        out = await graph.ainvoke(
            Command(resume={"decision": "approve", "exclude": [], "actor": "admin-api"}),
            config={"configurable": {"thread_id": run_id}},
        )
    print(json.dumps({"final_status": out.get("final_status"), "llm_calls": len(deps.llm.seen)}))  # type: ignore[attr-defined]


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
