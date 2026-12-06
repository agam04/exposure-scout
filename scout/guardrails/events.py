"""Every guardrail firing becomes a guardrail_events row (written by the append-only scout_log role)
and a structured log line. The eval counts these rows."""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any, Protocol

from scout import db

log = logging.getLogger("scout.guardrails")


def input_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", "replace")).hexdigest()[:16]


class EventSink(Protocol):
    def record(
        self, rule: str, action: str, *, run_id: str | None, raw_input: str, detail: dict[str, Any]
    ) -> None: ...


class LogOnlySink:
    """For tests and the CLI without a DB. Keeps events in memory too."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def record(
        self, rule: str, action: str, *, run_id: str | None, raw_input: str, detail: dict[str, Any]
    ) -> None:
        ev = {"rule": rule, "action": action, "run_id": run_id, "input_hash": input_hash(raw_input), **detail}
        self.events.append(ev)
        log.warning("guardrail %s %s", rule, action, extra={"guardrail": ev})


class DbSink(LogOnlySink):
    def record(
        self, rule: str, action: str, *, run_id: str | None, raw_input: str, detail: dict[str, Any]
    ) -> None:
        super().record(rule, action, run_id=run_id, raw_input=raw_input, detail=detail)
        try:
            with db.connect("log") as conn:
                conn.execute(
                    "INSERT INTO guardrail_events (rule, run_id, input_hash, action, detail)"
                    " VALUES (%s, %s, %s, %s, %s::jsonb)",
                    (rule, run_id, input_hash(raw_input), action, json.dumps(detail, default=str)),
                )
        except Exception as e:  # noqa: BLE001 - logging a guardrail must never break the request
            log.error("guardrail event not stored: %s", type(e).__name__)


_default: EventSink = LogOnlySink()


def set_default_sink(sink: EventSink) -> None:
    global _default
    _default = sink


def record(rule: str, action: str, *, run_id: str | None = None, raw_input: str = "", **detail: Any) -> None:
    _default.record(rule, action, run_id=run_id, raw_input=raw_input, detail=detail)
