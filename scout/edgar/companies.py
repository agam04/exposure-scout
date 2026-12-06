"""Company resolution from SEC company_tickers.json (G6 for the target, G1 for counterparties)."""

from __future__ import annotations

import re
import time
from typing import Any

from pydantic import BaseModel

from scout.edgar.client import SecClient

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
_SUFFIX = re.compile(
    r"\b(incorporated|inc|corporation|corp|company|co|ltd|limited|plc|llc|lp|sa|nv|ag|se|holdings?|group|"
    r"the)\b"
)

# Common short names that do not match the SEC title. Small and explicit on purpose.
ALIASES = {
    "tsmc": "TSM",
    "taiwan semiconductor": "TSM",
    "corning": "GLW",
    "google": "GOOGL",
    "facebook": "META",
    "samsung": None,  # not an SEC registrant: must stay unresolved, never guessed
}


class Company(BaseModel):
    cik: str  # zero-padded 10 digits
    ticker: str
    title: str


def norm_name(name: str) -> str:
    n = name.lower().replace("&", " and ")
    n = re.sub(r"/[a-z]{2}/?$", " ", n)  # 'CORNING INC /NY'
    n = re.sub(r"[^a-z0-9 ]", " ", n)
    n = _SUFFIX.sub(" ", n)
    return re.sub(r"\s+", " ", n).strip()


class CompanyIndex:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.by_ticker: dict[str, Company] = {}
        self.by_name: dict[str, list[Company]] = {}
        self.by_cik: dict[str, Company] = {}
        for r in rows:
            c = Company(
                cik=str(r["cik_str"]).zfill(10), ticker=str(r["ticker"]).upper(), title=str(r["title"])
            )
            self.by_ticker.setdefault(c.ticker, c)
            self.by_cik.setdefault(c.cik, c)
            self.by_name.setdefault(norm_name(c.title), []).append(c)

    def resolve(self, query: str) -> Company | None:
        """Exact ticker, alias, or exact normalized name with a single CIK. Otherwise None.
        No fuzzy guessing: an unresolved company is reported as unresolved."""
        q = query.strip()
        if not q:
            return None
        if q.upper() in self.by_ticker and (q.isupper() or len(q) <= 5):
            return self.by_ticker[q.upper()]
        key = norm_name(q)
        if key in ALIASES:
            t = ALIASES[key]
            return self.by_ticker.get(t) if t else None
        cands = {c.cik: c for c in self.by_name.get(key, [])}
        if len(cands) == 1:
            return next(iter(cands.values()))
        return None

    def candidates(self, query: str, limit: int = 5) -> list[Company]:
        """For the UI picker when resolve() fails: names that start with the query."""
        key = norm_name(query)
        if not key:
            return []
        out = [c for name, cs in self.by_name.items() if name.startswith(key) for c in cs]
        return sorted(out, key=lambda c: len(c.title))[:limit]


_cache: tuple[float, CompanyIndex] | None = None
TTL_SECONDS = 24 * 3600


async def company_index(client: SecClient) -> CompanyIndex:
    global _cache
    if _cache and time.monotonic() - _cache[0] < TTL_SECONDS:
        return _cache[1]
    resp = await client.get(TICKERS_URL)
    idx = CompanyIndex(list(resp.json().values()))
    _cache = (time.monotonic(), idx)
    return idx
