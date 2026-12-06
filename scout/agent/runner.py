"""Starts and tracks runs. Orchestration lives in the web process, not in agent nodes: the runner owns
the run row's status (writer role); nodes only read, append telemetry, or persist at the end."""

from __future__ import annotations

import asyncio
import logging
from datetime import date
from typing import Any, Literal

from scout import db
from scout.agent.deps import DbRecorder, DbRevisions, Deps
from scout.agent.graph import build_graph
from scout.agent.store import DbStore
from scout.config import get_settings
from scout.edgar.client import SecClient
from scout.edgar.companies import Company, company_index
from scout.edgar.fetch import PostgresCache
from scout.llm.nim import LlmError, NimClient
from scout.memory.store import DbMemory

log = logging.getLogger("scout.runner")
_deps: Deps | None = None
_saver: Any = None
_sec: SecClient | None = None
_tasks: set[asyncio.Task[dict[str, Any]]] = set()


def sec() -> SecClient:
    global _sec
    if _sec is None:
        _sec = SecClient()
    return _sec


async def checkpointer() -> Any:
    """F3/F4: LangGraph checkpoints in Neon (scout_ckpt role), so a paused or interrupted run survives a
    container restart. One pool per process."""
    global _saver
    if _saver is None:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import AsyncConnectionPool

        pool: AsyncConnectionPool[Any] = AsyncConnectionPool(
            db.dsn("ckpt"),
            min_size=1,
            max_size=4,
            open=False,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        )
        await pool.open()
        _saver = AsyncPostgresSaver(pool)  # tables are created by scripts/migrate.py, not at runtime
    return _saver


async def get_deps() -> Deps:
    global _deps
    if _deps is None:
        s = get_settings()
        _deps = Deps(
            settings=s,
            sec=sec(),
            llm=NimClient(s),  # raises LlmError(no_api_key) if NIM is not configured
            companies=await company_index(sec()),
            cache=PostgresCache(),
            recorder=DbRecorder(),
            revisions=DbRevisions(),
            store=DbStore(),
            memory=DbMemory(),
            guardrails_on=s.scout_guardrails == "on",
        )
    return _deps


def create_run(question: str, target: Company, window: tuple[date, date], mode: Literal["agent", "single_shot"]) -> str:
    with db.connect("writer") as conn:
        row = conn.execute(
            "INSERT INTO runs (question, target_cik, target_name, mode, window_start, window_end)"
            " VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
            (question, target.cik, target.title, mode, window[0], window[1]),
        ).fetchone()
    assert row is not None
    return str(row[0])


def set_status(run_id: str, status: str, error: str | None = None) -> None:
    with db.connect("writer") as conn:
        conn.execute(
            "UPDATE runs SET status = %s, error = %s, updated_at = now() WHERE id = %s",
            (status, error, run_id),
        )


async def execute(run_id: str, question: str, target: Company, window: tuple[date, date], mode: str) -> dict[str, Any]:
    set_status(run_id, "running")
    try:
        deps = await get_deps()
        graph = build_graph(deps, checkpointer=await checkpointer())
        out: dict[str, Any] = await graph.ainvoke(
            {
                "run_id": run_id,
                "question": question,
                "target": target.model_dump(),
                "window": [window[0].isoformat(), window[1].isoformat()],
                "forms": ["10-K", "10-Q", "20-F"],
                "mode": mode,
            },
            config={"configurable": {"thread_id": run_id}},
        )
        set_status(run_id, "budget_exceeded" if out.get("budget_exceeded") else "done")
        return out
    except LlmError as e:
        log.error("run failed", extra={"run_id": run_id, "kind": e.kind})
        set_status(run_id, "failed", f"llm:{e.kind}")
    except Exception as e:  # noqa: BLE001 - the run row must always end in a final state
        log.exception("run failed", extra={"run_id": run_id})
        set_status(run_id, "failed", type(e).__name__)
    return {}


def start(question: str, target: Company, window: tuple[date, date], mode: Literal["agent", "single_shot"]) -> str:
    run_id = create_run(question, target, window, mode)
    task = asyncio.create_task(execute(run_id, question, target, window, mode))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return run_id
