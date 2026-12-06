"""fetch_sections: download one filing document, keep the relevant sections as passages with offsets,
and cache the result in Postgres by (accession, doc_url)."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import date
from typing import Any, Protocol, cast

from pydantic import BaseModel

from scout import db
from scout.edgar.client import SecClient, SecError
from scout.edgar.sections import Passage, Section, find_sections, html_to_text, make_passages

log = logging.getLogger("scout.edgar")
_ARCHIVE_URL = re.compile(r"^https://www\.sec\.gov/Archives/edgar/data/(\d+)/(\d{18})/[\w.\-]+$")
MAX_BYTES = 40 * 1024 * 1024


class FilingDoc(BaseModel):
    accession: str
    doc_url: str
    cik: str | None
    form: str
    filing_date: date | None
    text_sha256: str
    n_chars: int
    sections: list[Section]
    passages: list[Passage]
    cached: bool = False


class FilingCache(Protocol):
    def get(self, accession: str, doc_url: str) -> FilingDoc | None: ...
    def put(self, doc: FilingDoc) -> None: ...


class NoCache:
    def get(self, accession: str, doc_url: str) -> FilingDoc | None:
        return None

    def put(self, doc: FilingDoc) -> None:
        return None


class PostgresCache:
    """Reads with the agent's read-only role, writes with the append-only scout_log role (G4)."""

    def get(self, accession: str, doc_url: str) -> FilingDoc | None:
        try:
            with db.connect("ro") as conn:
                row = conn.execute(
                    "SELECT cik, form, filing_date, text_sha256, n_chars, sections, passages"
                    " FROM filing_cache WHERE accession = %s AND doc_url = %s",
                    (accession, doc_url),
                ).fetchone()
        except Exception as e:  # noqa: BLE001 - a cache miss is fine, a crash is not
            log.warning("filing cache read failed: %s", type(e).__name__)
            return None
        if not row:
            return None
        cik, form, fdate, sha, n, sections, passages = row
        return FilingDoc(
            accession=accession,
            doc_url=doc_url,
            cik=cik,
            form=form or "",
            filing_date=fdate,
            text_sha256=sha,
            n_chars=n,
            sections=[Section.model_validate(s) for s in cast(list[Any], sections)],
            passages=[Passage.model_validate(p) for p in cast(list[Any], passages)],
            cached=True,
        )

    def put(self, doc: FilingDoc) -> None:
        try:
            with db.connect("log") as conn:
                conn.execute(
                    "INSERT INTO filing_cache (accession, doc_url, cik, form, filing_date, text_sha256,"
                    " n_chars, sections, passages) VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb)"
                    " ON CONFLICT DO NOTHING",
                    (
                        doc.accession,
                        doc.doc_url,
                        doc.cik,
                        doc.form,
                        doc.filing_date,
                        doc.text_sha256,
                        doc.n_chars,
                        json.dumps([s.model_dump() for s in doc.sections]),
                        json.dumps([p.model_dump() for p in doc.passages]),
                    ),
                )
        except Exception as e:  # noqa: BLE001
            log.warning("filing cache write failed: %s", type(e).__name__)


def parse_archive_url(url: str) -> tuple[str, str]:
    """-> (cik, accession with dashes). Only EDGAR archive document URLs are accepted."""
    m = _ARCHIVE_URL.match(url)
    if not m:
        raise SecError("bad_doc_url", url, msg="not an EDGAR archive document URL")
    raw = m.group(2)
    return m.group(1).zfill(10), f"{raw[:10]}-{raw[10:12]}-{raw[12:]}"


async def fetch_sections(
    client: SecClient,
    doc_url: str,
    *,
    form: str = "10-K",
    filing_date: date | None = None,
    cache: FilingCache | None = None,
) -> FilingDoc:
    cache = cache or NoCache()
    if doc_url.startswith("fixture://"):
        cik, accession = None, "fixture-" + doc_url.rsplit("/", 1)[-1]
    else:
        cik, accession = parse_archive_url(doc_url)
    hit = cache.get(accession, doc_url)
    if hit:
        return hit
    resp = await client.get(doc_url)
    if len(resp.content) > MAX_BYTES:
        raise SecError("too_large", doc_url, msg=f"{len(resp.content)} bytes")
    text = html_to_text(resp.content.decode("utf-8", errors="replace"))
    sections = find_sections(text, form)
    passages = make_passages(accession, text, sections)
    doc = FilingDoc(
        accession=accession,
        doc_url=doc_url,
        cik=cik,
        form=form,
        filing_date=filing_date,
        text_sha256=hashlib.sha256(text.encode()).hexdigest(),
        n_chars=len(text),
        sections=sections,
        passages=passages,
    )
    cache.put(doc)
    return doc
