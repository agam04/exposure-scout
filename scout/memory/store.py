"""F3: long-term memory in Neon Postgres.

Recall is deterministic SQL keyed by the target's CIK, newest first. For each (counterparty, relationship)
pair only the newest correction counts ("newest wins"). The LLM never chooses what to recall.
Writes come only from the authenticated web UI, with the writer role (G4), and are sanitized (G7).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from scout import db
from scout.edgar.companies import norm_name
from scout.guardrails import events
from scout.guardrails.injection import detect_injection

# CAPMAP:F3:start
Verdict = Literal["wrong", "right"]
MAX_NOTE = 280


@dataclass
class Memory:
    corrections: list[dict[str, Any]] = field(default_factory=list)  # newest per pair only
    watchlist: dict[str, Any] | None = None
    reports: list[dict[str, Any]] = field(default_factory=list)  # last 3 for this target

    def suppressed(self) -> list[list[str]]:
        """[(counterparty_key, relationship)] for pairs whose newest correction says wrong."""
        return [[c["counterparty_key"], c["relationship_type"]] for c in self.corrections if c["verdict"] == "wrong"]

    def ids(self) -> dict[str, list[str]]:
        return {
            "corrections": [str(c["id"]) for c in self.corrections],
            "reports": [str(r["id"]) for r in self.reports],
            "watchlist": [str(self.watchlist["id"])] if self.watchlist else [],
        }


class MemoryStore(Protocol):
    def recall(self, target_cik: str) -> Memory: ...


RECALL_CORRECTIONS = """
SELECT DISTINCT ON (counterparty_key, relationship_type)
       id, created_at, counterparty, counterparty_key, relationship_type, verdict, note, note_flagged
  FROM corrections
 WHERE target_cik = %s
 ORDER BY counterparty_key, relationship_type, created_at DESC, id DESC
"""
RECALL_REPORTS = """
SELECT r.id, r.created_at, r.status, r.summary, count(f.id) AS n_findings
  FROM reports r LEFT JOIN findings f ON f.report_id = r.id AND NOT f.excluded
 WHERE r.target_cik = %s
 GROUP BY r.id
 ORDER BY r.created_at DESC, r.id DESC
 LIMIT 3
"""
RECALL_WATCH = "SELECT id, created_at, note FROM watchlist WHERE target_cik = %s ORDER BY created_at DESC LIMIT 1"


def _dicts(cur: Any) -> list[dict[str, Any]]:
    cols = [c.name for c in cur.description or []]
    return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


class DbMemory:
    """Reads with the agent's read-only role."""

    def recall(self, target_cik: str) -> Memory:
        with db.connect("ro") as conn:
            corr = _dicts(conn.execute(RECALL_CORRECTIONS, (target_cik,)))
            reps = _dicts(conn.execute(RECALL_REPORTS, (target_cik,)))
            watch = _dicts(conn.execute(RECALL_WATCH, (target_cik,)))
        for row in (*corr, *reps, *watch):
            row["id"] = str(row["id"])
        corr.sort(key=lambda c: c["created_at"], reverse=True)  # newest first for display and the planner
        return Memory(corrections=corr, watchlist=watch[0] if watch else None, reports=reps)


class EmptyMemory:
    def recall(self, target_cik: str) -> Memory:
        return Memory()


def counterparty_key(exposed_cik: str | None, exposed_company: str) -> str:
    """Must match the key the G1 verifier uses for suppression."""
    return exposed_cik or norm_name(exposed_company)


# CAPMAP:F3:end


# CAPMAP:G7:start
class CorrectionError(ValueError):
    pass


def clean_note(note: str, *, field_name: str = "note") -> tuple[str, bool]:
    """G7: cap length, strip control characters, run the G2 detector. A flagged note is stored for the
    human record but never shown to the LLM."""
    note = "".join(ch for ch in note if ch.isprintable() or ch == " ").strip()
    if len(note) > MAX_NOTE:
        raise CorrectionError(f"{field_name} is limited to {MAX_NOTE} characters")
    hits = detect_injection(note) if note else []
    if hits:
        events.record("G7", "note_flagged", raw_input=note, field=field_name, patterns=hits)
    return note, bool(hits)


def save_correction(finding_id: str, verdict: str, note: str = "") -> str:
    """Structured write: the counterparty and relationship come from the stored finding, not from the
    request. The user only picks a verdict from a dropdown and may add a short note."""
    if verdict not in ("wrong", "right"):
        raise CorrectionError("verdict must be wrong or right")
    try:
        uuid.UUID(finding_id)
    except ValueError as e:
        raise CorrectionError("unknown finding") from e
    note, flagged = clean_note(note)
    with db.connect("writer") as conn:
        row = conn.execute(
            "SELECT target_cik, exposed_company, exposed_cik, target_role FROM findings WHERE id = %s", (finding_id,)
        ).fetchone()
        if row is None:
            raise CorrectionError("unknown finding")
        target_cik, company, cik, role = row
        out = conn.execute(
            "INSERT INTO corrections (target_cik, counterparty, counterparty_key, relationship_type, verdict, note,"
            " note_flagged, finding_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (
                target_cik,
                company,
                counterparty_key(str(cik) if cik else None, str(company)),
                role,
                verdict,
                note,
                flagged,
                finding_id,
            ),
        ).fetchone()
    assert out is not None
    return str(out[0])


def add_watch(target_cik: str, target_name: str, note: str = "") -> str:
    note, flagged = clean_note(note)
    if flagged:
        note = ""  # watchlist notes are only for people; a flagged one is dropped rather than stored
    with db.connect("writer") as conn:
        out = conn.execute(
            "INSERT INTO watchlist (target_cik, target_name, note) VALUES (%s,%s,%s) RETURNING id",
            (target_cik, target_name, note),
        ).fetchone()
    assert out is not None
    return str(out[0])


def remove_watch(target_cik: str) -> None:
    with db.connect("writer") as conn:
        conn.execute("DELETE FROM watchlist WHERE target_cik = %s", (target_cik,))


# CAPMAP:G7:end
