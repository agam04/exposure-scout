"""search_edgar: EDGAR full-text search (efts). Keyword/phrase only, no natural language. That is why the
agent has to write and refine queries (F1)."""

from __future__ import annotations

import re
from datetime import date

from pydantic import BaseModel

from scout.edgar.client import SecClient

EFTS_URL = "https://efts.sec.gov/LATEST/search-index"
ARCHIVES = "https://www.sec.gov/Archives/edgar/data"
_NAME = re.compile(r"^(.*?)\s*(?:\(([^)]*)\)\s*)?\(CIK\s*(\d+)\)\s*$")


class Hit(BaseModel):
    accession: str
    cik: str  # 10-digit, zero padded, as EDGAR shows it
    company: str
    tickers: list[str]
    form: str
    file_type: str
    filing_date: date
    period_ending: date | None
    doc_url: str


class SearchResult(BaseModel):
    query: str
    forms: list[str]
    start: date
    end: date
    total: int
    hits: list[Hit]


def parse_display_name(name: str) -> tuple[str, list[str], str | None]:
    """'KLA CORP  (KLAC)  (CIK 0000319201)' -> ('KLA CORP', ['KLAC'], '0000319201')."""
    m = _NAME.match(name.strip())
    if not m:
        return name.strip(), [], None
    tickers = [t.strip() for t in (m.group(2) or "").split(",") if t.strip()]
    return m.group(1).strip(), tickers, m.group(3)


def doc_url(cik: str, accession: str, filename: str) -> str:
    return f"{ARCHIVES}/{int(cik)}/{accession.replace('-', '')}/{filename}"


def parse_hits(payload: dict[str, object]) -> tuple[int, list[Hit]]:
    hits_obj = payload.get("hits")
    if not isinstance(hits_obj, dict):
        return 0, []
    total = int((hits_obj.get("total") or {}).get("value", 0))
    out: list[Hit] = []
    seen: set[tuple[str, str]] = set()
    for h in hits_obj.get("hits") or []:
        src, hid = h.get("_source") or {}, str(h.get("_id", ""))
        accession, _, filename = hid.partition(":")
        ciks, names = src.get("ciks") or [], src.get("display_names") or []
        if not accession or not filename or not ciks:
            continue
        # Multi-filer docs list several CIKs. The first is the primary filer.
        name, tickers, _ = parse_display_name(names[0] if names else "")
        key = (accession, filename)
        if key in seen:
            continue
        seen.add(key)
        out.append(
            Hit(
                accession=accession,
                cik=str(ciks[0]).zfill(10),
                company=name,
                tickers=tickers,
                form=src.get("form") or src.get("root_forms", [""])[0],
                file_type=src.get("file_type") or "",
                filing_date=date.fromisoformat(src["file_date"]),
                period_ending=date.fromisoformat(src["period_ending"]) if src.get("period_ending") else None,
                doc_url=doc_url(str(ciks[0]), accession, filename),
            )
        )
    return total, out


async def search_edgar(
    client: SecClient,
    query: str,
    forms: list[str],
    start: date,
    end: date,
    *,
    page: int = 0,
) -> SearchResult:
    if start > end:
        raise ValueError("start date is after end date")
    params = {
        "q": query,
        "forms": ",".join(forms),
        "dateRange": "custom",
        "startdt": start.isoformat(),
        "enddt": end.isoformat(),
    }
    if page:
        params["from"] = str(page * 100)
    resp = await client.get(EFTS_URL, params=params)
    total, hits = parse_hits(resp.json())
    # Window is enforced again here, not trusted to the server (G1 relies on it).
    hits = [h for h in hits if start <= h.filing_date <= end]
    return SearchResult(query=query, forms=forms, start=start, end=end, total=total, hits=hits)
