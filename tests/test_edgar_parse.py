"""search hit parsing, section finding, passage offsets, company resolution, fetch + cache."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from scout.config import Settings
from scout.edgar.client import SecClient, SecError
from scout.edgar.companies import CompanyIndex, norm_name
from scout.edgar.fetch import FilingDoc, fetch_sections, parse_archive_url
from scout.edgar.search import parse_display_name, parse_hits, search_edgar
from scout.edgar.sections import find_sections, html_to_text, make_passages, normalize_ws

FIX = Path(__file__).parent / "fixtures"
S = Settings(sec_user_agent="Scout Tests tests@example.com", scout_env="test", _env_file=None)  # type: ignore[call-arg]


async def no_sleep(_: float) -> None:
    return None


# ---- search -------------------------------------------------------------------------------------


def test_display_name_parsing() -> None:
    assert parse_display_name("KLA CORP  (KLAC)  (CIK 0000319201)") == ("KLA CORP", ["KLAC"], "0000319201")
    assert parse_display_name("Butterfly Network, Inc.  (BFLY, BFLY-WT)  (CIK 0001804176)")[1] == [
        "BFLY",
        "BFLY-WT",
    ]
    assert parse_display_name("OLD CO  (CIK 0009999999)") == ("OLD CO", [], "0009999999")


def test_parse_hits_dedupes_and_builds_doc_url() -> None:
    total, hits = parse_hits(json.loads((FIX / "efts_sample.json").read_text()))
    assert total == 3 and len(hits) == 3
    assert (
        hits[0].doc_url
        == "https://www.sec.gov/Archives/edgar/data/319201/000031920125000024/klac-20250630.htm"
    )
    assert hits[0].filing_date == date(2025, 8, 8) and hits[0].cik == "0000319201"


@pytest.mark.anyio
async def test_search_sends_params_and_enforces_window() -> None:
    seen = {}

    def handler(r: httpx.Request) -> httpx.Response:
        seen.update(dict(r.url.params))
        return httpx.Response(200, content=(FIX / "efts_sample.json").read_bytes())

    c = SecClient(S, transport=httpx.MockTransport(handler), sleep=no_sleep)
    res = await search_edgar(c, '"Taiwan Semiconductor"', ["10-K"], date(2024, 1, 1), date(2025, 12, 31))
    assert seen["q"] == '"Taiwan Semiconductor"' and seen["forms"] == "10-K"
    assert seen["startdt"] == "2024-01-01" and seen["enddt"] == "2025-12-31"
    # The 2023 hit is outside the window and is dropped even though the server returned it.
    assert [h.accession for h in res.hits] == ["0000319201-25-000024", "0001628280-25-009036"]


@pytest.mark.anyio
async def test_search_rejects_inverted_window() -> None:
    c = SecClient(S, transport=httpx.MockTransport(lambda r: httpx.Response(200)), sleep=no_sleep)
    with pytest.raises(ValueError):
        await search_edgar(c, "x", ["10-K"], date(2025, 1, 2), date(2025, 1, 1))


# ---- sections and passages ----------------------------------------------------------------------

FILLER = "<p>" + ("Lorem ipsum dolor sit amet. " * 40) + "</p>"
TENK = f"""<html><head><title>x</title><style>p{{}}</style></head><body>
<p>TABLE OF CONTENTS</p>
<p>Item 1. Business</p><p>Item 1A. Risk Factors</p><p>Item 1B. Unresolved Staff Comments</p>
<p>Item 2. Properties</p><p>Item 7. Management's Discussion</p><p>Item 8. Financial Statements</p>
<p>ITEM 1. BUSINESS</p>{FILLER}<p>We rely on Taiwan Semiconductor Manufacturing Company Limited (&#8220;TSMC&#8221;)
to manufacture substantially all of our wafers.</p>{FILLER}
<p>ITEM 1A. RISK FACTORS</p>{FILLER * 3}
<p>ITEM 1B. UNRESOLVED STAFF COMMENTS</p><p>None.</p>
<p>ITEM 2. PROPERTIES</p>{FILLER}
<p>ITEM 7. MANAGEMENT&#8217;S DISCUSSION</p>{FILLER * 2}
<p>ITEM 8. FINANCIAL STATEMENTS</p>{FILLER}<p>Note 12. Concentration of credit risk: Customer A accounted
for 23% of revenue.</p>{FILLER}
</body></html>"""


def test_html_to_text_drops_markup_and_decodes_entities() -> None:
    t = html_to_text(TENK)
    assert "<p>" not in t and "p{}" not in t
    assert "“TSMC”" in t


def test_sections_skip_table_of_contents() -> None:
    t = html_to_text(TENK)
    secs = {s.name: s for s in find_sections(t, "10-K")}
    assert set(secs) == {"business", "risk_factors", "mdna"}
    assert t[secs["business"].start :].startswith("ITEM 1. BUSINESS")
    assert "TSMC" in t[secs["business"].start : secs["business"].end]


def test_passage_offsets_are_exact_and_concentration_notes_included() -> None:
    t = html_to_text(TENK)
    ps = make_passages("acc", t, find_sections(t, "10-K"))
    assert ps and all(t[p.start : p.end] == p.text for p in ps)
    assert len({p.id for p in ps}) == len(ps)
    assert any(p.section == "concentration" and "Customer A" in p.text for p in ps)
    assert any("TSMC" in p.text for p in ps)


def test_giant_paragraph_is_split() -> None:
    t = "Item 1. Business\n" + ("A long sentence about suppliers. " * 600)
    ps = make_passages("k", t, find_sections(t, "10-K"), hard_max=4000)
    assert all(len(p.text) <= 4000 for p in ps) and all(t[p.start : p.end] == p.text for p in ps)


def test_no_item_headings_falls_back_to_document() -> None:
    t = html_to_text("<p>Risk Factors</p>" + FILLER * 5)
    assert [s.name for s in find_sections(t, "10-K")] == ["document"]


def test_normalize_ws_is_idempotent() -> None:
    x = "a  b\t\tc\n\n\n\nd "
    assert normalize_ws(normalize_ws(x)) == normalize_ws(x) == "a b c\n\nd"


# ---- companies ----------------------------------------------------------------------------------

ROWS = [
    {"cik_str": 24741, "ticker": "GLW", "title": "CORNING INC /NY"},
    {"cik_str": 1046179, "ticker": "TSM", "title": "TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD"},
    {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
    {"cik_str": 1, "ticker": "ABCA", "title": "Acme Corp"},
    {"cik_str": 2, "ticker": "ABCB", "title": "Acme Inc"},
]


def test_resolve_ticker_alias_and_name() -> None:
    idx = CompanyIndex(ROWS)
    assert idx.resolve("GLW").cik == "0000024741"  # type: ignore[union-attr]
    assert idx.resolve("Corning").ticker == "GLW"  # type: ignore[union-attr]
    assert idx.resolve("TSMC").ticker == "TSM"  # type: ignore[union-attr]
    assert idx.resolve("Apple Inc").ticker == "AAPL"  # type: ignore[union-attr]


def test_ambiguous_and_unknown_stay_unresolved() -> None:
    idx = CompanyIndex(ROWS)
    assert idx.resolve("Acme") is None  # two CIKs share the normalized name: never guess
    assert idx.resolve("Samsung") is None
    assert idx.resolve("") is None
    assert {c.ticker for c in idx.candidates("Acme")} == {"ABCA", "ABCB"}


def test_norm_name() -> None:
    assert norm_name("CORNING INC /NY") == "corning"
    assert norm_name("Johnson & Johnson") == "johnson and johnson"


# ---- fetch ----------------------------------------------------------------------------------------

URL = "https://www.sec.gov/Archives/edgar/data/319201/000031920125000024/klac-20250630.htm"


def test_parse_archive_url() -> None:
    assert parse_archive_url(URL) == ("0000319201", "0000319201-25-000024")
    with pytest.raises(SecError):
        parse_archive_url("https://www.sec.gov/cgi-bin/browse-edgar?action=x")


class MemCache:
    def __init__(self) -> None:
        self.d: dict[tuple[str, str], FilingDoc] = {}

    def get(self, a: str, u: str) -> FilingDoc | None:
        d = self.d.get((a, u))
        return d.model_copy(update={"cached": True}) if d else None

    def put(self, doc: FilingDoc) -> None:
        self.d[(doc.accession, doc.doc_url)] = doc


@pytest.mark.anyio
async def test_fetch_uses_cache_on_second_call() -> None:
    calls = {"n": 0}

    def handler(r: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, text=TENK)

    c = SecClient(S, transport=httpx.MockTransport(handler), sleep=no_sleep)
    cache = MemCache()
    d1 = await fetch_sections(c, URL, cache=cache)
    d2 = await fetch_sections(c, URL, cache=cache)
    assert calls["n"] == 1 and not d1.cached and d2.cached
    assert d1.accession == "0000319201-25-000024" and d1.passages == d2.passages
