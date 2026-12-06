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


class MemoryStore:
    def __init__(self) -> None:
        self.saved: list[dict[str, Any]] = []

    def save(
        self, run_id: str, target: dict[str, str], summary: str, findings: list[dict[str, Any]], meta: dict[str, Any]
    ) -> str:
        rid = str(uuid.uuid4())
        self.saved.append({"id": rid, "run_id": run_id, "summary": summary, "findings": findings, "meta": meta})
        return rid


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
