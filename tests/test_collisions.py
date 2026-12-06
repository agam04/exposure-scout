"""Name collisions: another SEC registrant whose name contains the target's (Owens Corning for Corning).
Found in a live run on 2026-12-06, where "Corning" queries mostly fetched Owens Corning and its suppliers."""

from __future__ import annotations

from datetime import date

from scout.agent.graph import name_variants
from scout.agent.schemas import Candidate
from scout.agent.verify import PassageMeta, verify_candidates
from scout.edgar.companies import CompanyIndex, collision_patterns, mask_collisions, name_clash_patterns
from scout.edgar.sections import Passage

IDX = CompanyIndex(
    [
        {"cik_str": 24741, "ticker": "GLW", "title": "CORNING INC /NY"},
        {"cik_str": 1370946, "ticker": "OC", "title": "Owens Corning"},
        {"cik_str": 1046179, "ticker": "TSM", "title": "TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD"},
    ]
)
GLW = IDX.by_ticker["GLW"]


def test_variants_exclude_ticker() -> None:
    assert "GLW" not in name_variants(GLW) and "TSM" not in name_variants(IDX.by_ticker["TSM"])


def test_collisions_found_from_sec_names() -> None:
    assert [c.title for c in IDX.collisions(GLW, name_variants(GLW))] == ["Owens Corning"]
    assert IDX.collisions(IDX.by_ticker["TSM"], name_variants(IDX.by_ticker["TSM"])) == []


def test_mask_removes_only_the_other_company() -> None:
    pats = collision_patterns(IDX.collisions(GLW, ["Corning"]))
    assert "Corning" not in mask_collisions("We buy shingles from Owens Corning.", pats)
    assert "Corning" in mask_collisions("We buy glass from Corning Incorporated and Owens  Corning.", pats)


def test_g1_drops_quote_that_only_names_the_colliding_company() -> None:
    text = "We purchase roofing shingles primarily from Owens Corning and GAF under annual supply agreements."
    meta = PassageMeta(
        passage=Passage(id="p", section="business", start=0, end=len(text), text=text),
        accession="a",
        doc_url="https://www.sec.gov/x",
        form="10-K",
        filing_date=date(2026, 2, 1),
        filer_cik="0000001",
        filer_name="BEACON ROOFING SUPPLY INC",
    )
    c = Candidate(
        company_name="Beacon", counterparty_name="Corning", relationship_type="supplier", quote=text, passage_id="p"
    )
    kept, drops = verify_candidates(
        [c],
        passages={"p": meta},
        target=GLW,
        target_names=["Corning"],
        window=(date(2024, 1, 1), date(2026, 12, 1)),
        resolve=IDX.resolve,
        collisions=collision_patterns(IDX.collisions(GLW, ["Corning"])),
    )
    assert kept == [] and drops[0].reason == "quote_does_not_name_target"


def test_non_registrant_clash_masked() -> None:
    # Dow Corning is not in SEC's ticker list; it comes from the static list. Real sentence from Kellanova's 10-K/A.
    pats = name_clash_patterns(GLW, IDX.collisions(GLW, ["Corning"]))
    bio = "She has experience as the CEO of Dow Corning, and service on several chemistry boards."
    assert "Corning" not in mask_collisions(bio, pats)
    assert "Corning" in mask_collisions("We purchase glass from Corning Incorporated.", pats)
    assert name_clash_patterns(IDX.by_ticker["TSM"], []) == []
