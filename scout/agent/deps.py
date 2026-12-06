"""Everything the graph nodes need, injected so tests can swap the network pieces."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel

from scout import db
from scout.agent.store import MemoryStore, ReportStore
from scout.config import Settings
from scout.edgar.client import SecClient
from scout.edgar.companies import CompanyIndex
from scout.edgar.fetch import FilingCache
from scout.llm.nim import Mode, Node, Result
from scout.memory.store import EmptyMemory
from scout.memory.store import MemoryStore as Recall

log = logging.getLogger("scout.agent")


class LLM(Protocol):
    async def structured[T: BaseModel](
        self,
        node: Node,
        messages: list[dict[str, str]],
        schema: type[T],
        *,
        run_id: str | None = None,
        model: str | None = None,
        mode: Mode | None = None,
    ) -> Result[T]: ...


class RoundRecorder(Protocol):
    def record(self, run_id: str, sub_question_id: str, round_no: int, query: str, data: dict[str, Any]) -> None: ...


class MemoryRecorder:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def record(self, run_id: str, sub_question_id: str, round_no: int, query: str, data: dict[str, Any]) -> None:
        self.rows.append({"run_id": run_id, "sq": sub_question_id, "round": round_no, "query": query, **data})


class DbRecorder(MemoryRecorder):
    """Appends research_rounds rows with the INSERT-only scout_log role (G4)."""

    def record(self, run_id: str, sub_question_id: str, round_no: int, query: str, data: dict[str, Any]) -> None:
        super().record(run_id, sub_question_id, round_no, query, data)
        try:
            with db.connect("log") as conn:
                conn.execute(
                    "INSERT INTO research_rounds (run_id, sub_question_id, round, query, data)"
                    " VALUES (%s, %s, %s, %s, %s::jsonb)",
                    (run_id, sub_question_id, round_no, query, json.dumps(data, default=str)),
                )
        except Exception as e:  # noqa: BLE001 - losing a telemetry row must not kill the run
            log.error("research_rounds insert failed: %s", type(e).__name__)


class RevisionRecorder(Protocol):
    def record(
        self,
        run_id: str,
        revision: int,
        trigger: str,
        triggers: list[dict[str, Any]],
        before: list[dict[str, Any]],
        after: list[dict[str, Any]],
        rationale: str,
    ) -> None: ...


class MemoryRevisions:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def record(
        self,
        run_id: str,
        revision: int,
        trigger: str,
        triggers: list[dict[str, Any]],
        before: list[dict[str, Any]],
        after: list[dict[str, Any]],
        rationale: str,
    ) -> None:
        self.rows.append(
            {
                "run_id": run_id,
                "revision": revision,
                "trigger": trigger,
                "triggers": triggers,
                "before": before,
                "after": after,
                "rationale": rationale,
            }
        )


class DbRevisions(MemoryRevisions):
    """plan_revisions rows, appended by the INSERT-only scout_log role."""

    def record(
        self,
        run_id: str,
        revision: int,
        trigger: str,
        triggers: list[dict[str, Any]],
        before: list[dict[str, Any]],
        after: list[dict[str, Any]],
        rationale: str,
    ) -> None:
        super().record(run_id, revision, trigger, triggers, before, after, rationale)
        try:
            with db.connect("log") as conn:
                conn.execute(
                    "INSERT INTO plan_revisions (run_id, revision, trigger, triggers, before, after, rationale)"
                    " VALUES (%s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s)",
                    (
                        run_id,
                        revision,
                        trigger,
                        json.dumps(triggers),
                        json.dumps(before),
                        json.dumps(after),
                        rationale,
                    ),
                )
        except Exception as e:  # noqa: BLE001
            log.error("plan_revisions insert failed: %s", type(e).__name__)


@dataclass
class Deps:
    settings: Settings
    sec: SecClient
    llm: LLM
    companies: CompanyIndex
    cache: FilingCache
    recorder: RoundRecorder = field(default_factory=MemoryRecorder)
    revisions: RevisionRecorder = field(default_factory=MemoryRevisions)
    store: ReportStore = field(default_factory=MemoryStore)
    memory: Recall = field(default_factory=EmptyMemory)
    guardrails_on: bool = True
    # Attack harness only: extra search hits pointing at fixture:// filings. Honored only when
    # SCOUT_FIXTURES=on and SCOUT_ENV=local (the same switch SecClient uses for the fixture:// scheme).
    fixture_hits: list[Any] = field(default_factory=list)
