"""Admin-only endpoints that exercise the EDGAR client from the deployed container (C1 check)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from scout.edgar.client import SecClient, SecError
from scout.edgar.companies import company_index
from scout.edgar.fetch import PostgresCache, fetch_sections
from scout.edgar.search import search_edgar
from scout.web.auth import require_admin

router = APIRouter(prefix="/debug/edgar", dependencies=[Depends(require_admin)])
_client: SecClient | None = None


def sec() -> SecClient:
    global _client
    if _client is None:
        _client = SecClient()
    return _client


def _err(e: SecError) -> HTTPException:
    # A URL we refuse is the caller's mistake (400). Only SEC-side failures are a bad gateway (502).
    client_side = e.kind in ("bad_doc_url", "not_allowed", "fixture_missing")
    return HTTPException(status_code=400 if client_side else 502, detail=e.as_dict())


@router.get("/search")
async def debug_search(
    q: str = Query(min_length=1, max_length=200),
    forms: str = "10-K",
    start: date | None = None,
    end: date | None = None,
) -> dict[str, Any]:
    end = end or date.today()
    start = start or end - timedelta(days=365)
    try:
        res = await search_edgar(sec(), q, forms.split(","), start, end)
    except SecError as e:
        raise _err(e) from e
    return {"total": res.total, "returned": len(res.hits), "hits": [h.model_dump() for h in res.hits[:20]]}


@router.get("/fetch")
async def debug_fetch(url: str, form: str = "10-K") -> dict[str, Any]:
    try:
        doc = await fetch_sections(sec(), url, form=form, cache=PostgresCache())
    except SecError as e:
        raise _err(e) from e
    return {
        "accession": doc.accession,
        "cached": doc.cached,
        "n_chars": doc.n_chars,
        "sections": [s.model_dump() for s in doc.sections],
        "passages": len(doc.passages),
        "first_passage": doc.passages[0].model_dump() if doc.passages else None,
    }


@router.get("/resolve")
async def debug_resolve(name: str = Query(min_length=1, max_length=120)) -> dict[str, Any]:
    try:
        idx = await company_index(sec())
    except SecError as e:
        raise _err(e) from e
    c = idx.resolve(name)
    return {"resolved": c.model_dump() if c else None, "candidates": [x.title for x in idx.candidates(name)]}
