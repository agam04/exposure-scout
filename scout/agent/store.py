"""Report persistence. The only writes an agent run makes with the writer role (G4)."""

from __future__ import annotations

import json
import uuid
from typing import Any, Protocol

from scout import db


class ReportStore(Protocol):
    def save(
        self, run_id: str, target: dict[str, str], summary: str, findings: list[dict[str, Any]], meta: dict[str, Any]
    ) -> str: ...

    def finding_ids(self, report_id: str) -> list[str]: ...

    def finalize(self, report_id: str, decision: str, excluded: list[str]) -> str: ...


class MemoryStore:
    def __init__(self) -> None:
        self.saved: list[dict[str, Any]] = []

    def save(
        self, run_id: str, target: dict[str, str], summary: str, findings: list[dict[str, Any]], meta: dict[str, Any]
    ) -> str:
        rid = str(uuid.uuid4())
        fs = [{**f, "id": str(uuid.uuid4())} for f in findings]
        self.saved.append(
            {"id": rid, "run_id": run_id, "summary": summary, "findings": fs, "meta": meta, "status": "draft"}
        )
        return rid

    def finding_ids(self, report_id: str) -> list[str]:
        return [f["id"] for r in self.saved if r["id"] == report_id for f in r["findings"]]

    def finalize(self, report_id: str, decision: str, excluded: list[str]) -> str:
        status = "published" if decision == "approve" else "rejected"
        for r in self.saved:
            if r["id"] == report_id:
                r["status"], r["excluded"] = status, excluded
        return status


class DbStore:
    def save(
        self, run_id: str, target: dict[str, str], summary: str, findings: list[dict[str, Any]], meta: dict[str, Any]
    ) -> str:
        with db.connect("writer") as conn, conn.transaction():
            row = conn.execute(
                "INSERT INTO reports (run_id, target_cik, target_name, summary) VALUES (%s,%s,%s,%s) RETURNING id",
                (run_id, target["cik"], target["title"], summary),
            ).fetchone()
            assert row is not None
            report_id = str(row[0])
            for f in findings:
                conn.execute(
                    "INSERT INTO findings (report_id, run_id, target_cik, exposed_company, exposed_cik,"
                    " exposed_status, target_role, quote, passage_id, accession, doc_url, form, filing_date,"
                    " filer_cik, filer_name) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        report_id,
                        run_id,
                        f["target_cik"],
                        f["exposed_company"],
                        f["exposed_cik"],
                        f["exposed_status"],
                        f["target_role"],
                        f["quote"],
                        f["passage_id"],
                        f["accession"],
                        f["doc_url"],
                        f["form"],
                        f["filing_date"],
                        f["filer_cik"],
                        f["filer_name"],
                    ),
                )
            conn.execute(
                "UPDATE runs SET plan = %s::jsonb, updated_at = now() WHERE id = %s", (json.dumps(meta), run_id)
            )
        return report_id

    def finding_ids(self, report_id: str) -> list[str]:
        with db.connect("ro") as conn:
            rows = conn.execute("SELECT id FROM findings WHERE report_id = %s", (report_id,)).fetchall()
        return [str(r[0]) for r in rows]

    def finalize(self, report_id: str, decision: str, excluded: list[str]) -> str:
        """After a human decision (F4). Writer role."""
        status = "published" if decision == "approve" else "rejected"
        with db.connect("writer") as conn, conn.transaction():
            if excluded:
                conn.execute(
                    "UPDATE findings SET excluded = true WHERE report_id = %s AND id = ANY(%s::uuid[])",
                    (report_id, excluded),
                )
            conn.execute(
                "UPDATE reports SET status = %s, published_at = CASE WHEN %s = 'published' THEN now() END"
                " WHERE id = %s",
                (status, status, report_id),
            )
        return status
