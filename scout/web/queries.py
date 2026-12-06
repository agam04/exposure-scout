"""Read-only queries for pages (scout_agent_ro). Parameterized SQL only."""

from __future__ import annotations

from typing import Any

from scout import db


def _rows(sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    with db.connect("ro") as conn:
        cur = conn.execute(sql, params)
        cols = [c.name for c in cur.description or []]
        return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


def recent_runs(limit: int = 20) -> list[dict[str, Any]]:
    return _rows(
        "SELECT id, created_at, question, target_name, mode, status FROM runs ORDER BY created_at DESC LIMIT %s",
        (limit,),
    )


def run(run_id: str) -> dict[str, Any] | None:
    r = _rows("SELECT * FROM runs WHERE id = %s", (run_id,))
    return r[0] if r else None


def rounds(run_id: str) -> list[dict[str, Any]]:
    return _rows(
        "SELECT created_at, sub_question_id, round, query, data FROM research_rounds"
        " WHERE run_id = %s ORDER BY created_at",
        (run_id,),
    )


def report(run_id: str) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    reps = _rows("SELECT * FROM reports WHERE run_id = %s ORDER BY created_at DESC LIMIT 1", (run_id,))
    if not reps:
        return None, []
    fs = _rows(
        "SELECT * FROM findings WHERE report_id = %s ORDER BY exposed_company, filing_date DESC",
        (reps[0]["id"],),
    )
    return reps[0], fs


def plan_revisions(run_id: str) -> list[dict[str, Any]]:
    return _rows(
        "SELECT created_at, revision, trigger, triggers, before, after, rationale FROM plan_revisions"
        " WHERE run_id = %s ORDER BY revision",
        (run_id,),
    )


def guardrail_events(run_id: str) -> list[dict[str, Any]]:
    return _rows(
        "SELECT created_at, rule, action, input_hash, detail FROM guardrail_events"
        " WHERE run_id = %s ORDER BY created_at",
        (run_id,),
    )


def watchlist() -> list[dict[str, Any]]:
    return _rows("SELECT id, created_at, target_cik, target_name, note FROM watchlist ORDER BY created_at DESC")


def corrections(limit: int = 100) -> list[dict[str, Any]]:
    """All corrections newest first. `active` marks the newest one per (target, counterparty, relationship):
    the one recall uses. Older ones are shown as superseded."""
    return _rows(
        "SELECT c.*, (row_number() OVER (PARTITION BY target_cik, counterparty_key, relationship_type"
        " ORDER BY created_at DESC, id DESC) = 1) AS active"
        " FROM corrections c ORDER BY created_at DESC LIMIT %s",
        (limit,),
    )


def recent_reports(limit: int = 20) -> list[dict[str, Any]]:
    return _rows(
        "SELECT r.id, r.created_at, r.run_id, r.target_name, r.status, r.summary, count(f.id) AS n_findings"
        " FROM reports r LEFT JOIN findings f ON f.report_id = r.id GROUP BY r.id"
        " ORDER BY r.created_at DESC LIMIT %s",
        (limit,),
    )


def approvals(run_id: str) -> list[dict[str, Any]]:
    return _rows(
        "SELECT created_at, gate, decision, excluded, actor FROM approvals WHERE run_id = %s ORDER BY created_at",
        (run_id,),
    )


def guardrail_summary() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    counts = _rows(
        "SELECT rule, action, count(*) AS n, max(created_at) AS last FROM guardrail_events"
        " WHERE rule <> 'test' GROUP BY rule, action ORDER BY rule, action"
    )
    recent = _rows(
        "SELECT created_at, rule, action, run_id, detail FROM guardrail_events WHERE rule <> 'test'"
        " ORDER BY created_at DESC LIMIT 50"
    )
    return counts, recent
