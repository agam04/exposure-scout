"""Everything the graph nodes need, injected so tests can swap the network pieces."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel

from scout import db
from scout.config import Settings
from scout.edgar.client import SecClient
from scout.edgar.companies import CompanyIndex
from scout.edgar.fetch import FilingCache
from scout.llm.nim import Mode, Node, Result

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
    def record(
        self, run_id: str, sub_question_id: str, round_no: int, query: str, data: dict[str, Any]
    ) -> None: ...


class MemoryRecorder:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def record(
        self, run_id: str, sub_question_id: str, round_no: int, query: str, data: dict[str, Any]
    ) -> None:
        self.rows.append({"run_id": run_id, "sq": sub_question_id, "round": round_no, "query": query, **data})


class DbRecorder(MemoryRecorder):
    """Appends research_rounds rows with the INSERT-only scout_log role (G4)."""

    def record(
        self, run_id: str, sub_question_id: str, round_no: int, query: str, data: dict[str, Any]
    ) -> None:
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


@dataclass
class Deps:
    settings: Settings
    sec: SecClient
    llm: LLM
    companies: CompanyIndex
    cache: FilingCache
    recorder: RoundRecorder = field(default_factory=MemoryRecorder)
    guardrails_on: bool = True
