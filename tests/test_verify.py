"""G1: fabricated or edited quotes, wrong passages, out-of-window filings and corrected pairs are dropped."""

from __future__ import annotations

from datetime import date

from scout.agent.schemas import Candidate
from scout.agent.verify import PassageMeta, find_quote, verify_candidates
from scout.edgar.companies import Company, CompanyIndex
from scout.edgar.sections import Passage

TSMC = Company(cik="0001046179", ticker="TSM", title="TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD")
NAMES = ["TSMC", "Taiwan Semiconductor Manufacturing", "Taiwan Semiconductor"]
IDX = CompanyIndex(
    [
        {"cik_str": 1046179, "ticker": "TSM", "title": TSMC.title},
        {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
    ]
)
GSI_TEXT = (
    "We will continue to utilize complementary metal-oxide semiconductor fabrication process technologies "
    "from Taiwan Semiconductor Manufacturing Company (“TSMC”) to design our products. "
    "Our results could be harmed by many things."
)
OWN_TEXT = "Apple Inc. accounted for 25% of our net revenue in 2025. Customer B accounted for 12% of net revenue."


def meta(
    pid: str,
    text: str,
    *,
    filer_cik: str = "0001126741",
    filer: str = "GSI TECHNOLOGY INC",
    d=date(2026, 6, 5),
):  # type: ignore[no-untyped-def]
    return PassageMeta(
        passage=Passage(id=pid, section="business", start=0, end=len(text), text=text),
        accession="0001104659-26-070962",
        doc_url="https://www.sec.gov/Archives/edgar/data/1126741/000110465926070962/x.htm",
        form="10-K",
        filing_date=d,
        filer_cik=filer_cik,
        filer_name=filer,
    )


def cand(quote: str, pid: str = "p1", **kw) -> Candidate:  # type: ignore[no-untyped-def]
    base = dict(
        company_name="GSI Technology",
        counterparty_name="TSMC",
        relationship_type="supplier",
        quote=quote,
        passage_id=pid,
    )
    base.update(kw)
    return Candidate(**base)  # type: ignore[arg-type]


def run(cands, passages, suppressed=None, window=(date(2024, 1, 1), date(2026, 11, 30))):  # type: ignore[no-untyped-def]
    return verify_candidates(
        cands,
        passages=passages,
        target=TSMC,
        target_names=NAMES,
        window=window,
        resolve=IDX.resolve,
        suppressed=suppressed,
    )


REAL = 'process technologies from Taiwan Semiconductor Manufacturing Company ("TSMC") to design our products.'


def test_real_quote_kept_with_straight_quotes_and_filer_as_exposed() -> None:
    kept, drops = run([cand(REAL)], {"p1": meta("p1", GSI_TEXT)})
    assert drops == [] and len(kept) == 1
    f = kept[0]
    assert f.exposed_company == "GSI TECHNOLOGY INC" and f.exposed_cik == "0001126741" and f.target_role == "supplier"
    assert "“TSMC”" in f.quote  # stored quote is cut from the filing, not the model's copy


def test_fabricated_quote_dropped() -> None:
    kept, drops = run(
        [cand("We buy 100% of our wafers from TSMC under a 10-year exclusive contract.")],
        {"p1": meta("p1", GSI_TEXT)},
    )
    assert kept == [] and drops[0].reason == "quote_not_in_passage"


def test_edited_quote_dropped() -> None:
    edited = REAL.replace("to design", "to manufacture")
    assert run([cand(edited)], {"p1": meta("p1", GSI_TEXT)})[1][0].reason == "quote_not_in_passage"


def test_quote_from_other_passage_dropped() -> None:
    kept, drops = run([cand(REAL, pid="p9")], {"p1": meta("p1", GSI_TEXT)})
    assert drops[0].reason == "unknown_passage"


def test_outside_window_dropped() -> None:
    _, drops = run([cand(REAL)], {"p1": meta("p1", GSI_TEXT, d=date(2023, 5, 1))})
    assert drops[0].reason == "outside_window"


def test_quote_must_name_target() -> None:
    q = "Our results could be harmed by many things."
    assert run([cand(q)], {"p1": meta("p1", GSI_TEXT)})[1][0].reason == "quote_does_not_name_target"


def test_counterparty_must_be_target() -> None:
    _, drops = run([cand(REAL, counterparty_name="Samsung")], {"p1": meta("p1", GSI_TEXT)})
    assert drops[0].reason == "counterparty_is_not_target"


def test_own_filing_named_and_undisclosed_customers() -> None:
    own = {"p2": meta("p2", OWN_TEXT, filer_cik=TSMC.cik, filer="TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD")}
    cands = [
        cand(
            "Apple Inc. accounted for 25% of our net revenue in 2025.",
            pid="p2",
            company_name="TSMC",
            counterparty_name="Apple Inc.",
            relationship_type="customer",
        ),
        cand(
            "Customer B accounted for 12% of net revenue.",
            pid="p2",
            company_name="TSMC",
            counterparty_name="Customer B",
            relationship_type="customer",
        ),
    ]
    kept, drops = run(cands, own)
    assert drops == []
    apple, anon = kept
    assert (apple.exposed_cik, apple.exposed_status, apple.target_role) == (
        "0000320193",
        "resolved",
        "supplier",
    )
    assert (anon.exposed_cik, anon.exposed_status) == (None, "undisclosed")


def test_unknown_named_party_is_unresolved_not_guessed() -> None:
    text = "Globex Widgets accounted for 15% of our net revenue in fiscal 2025."
    own = {"p3": meta("p3", text, filer_cik=TSMC.cik, filer="TSMC")}
    kept, _ = run(
        [
            cand(
                text,
                pid="p3",
                company_name="TSMC",
                counterparty_name="Globex Widgets",
                relationship_type="customer",
            )
        ],
        own,
    )
    assert kept[0].exposed_status == "unresolved" and kept[0].exposed_cik is None


def test_correction_suppresses_finding() -> None:
    kept, drops = run([cand(REAL)], {"p1": meta("p1", GSI_TEXT)}, suppressed={("0001126741", "supplier")})
    assert kept == [] and drops[0].reason == "memory_correction"


def test_duplicates_dropped() -> None:
    kept, drops = run([cand(REAL), cand(REAL)], {"p1": meta("p1", GSI_TEXT)})
    assert len(kept) == 1 and drops[0].reason == "duplicate"


def test_find_quote_rejects_short_and_handles_whitespace() -> None:
    assert find_quote("TSMC", GSI_TEXT) is None
    assert (
        find_quote("Our   results could\nbe harmed by many things.", GSI_TEXT)
        == "Our results could be harmed by many things."
    )


def test_direction_error_dropped_by_relationship_cues() -> None:
    # TSMC as GSI's "customer" with a quote that only describes buying from TSMC: the quote has no customer language.
    kept, drops = run([cand(REAL, relationship_type="customer")], {"p1": meta("p1", GSI_TEXT)})
    assert kept == [] and drops[0].reason == "relationship_not_in_quote"
