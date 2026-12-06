"""G1: evidence verification. Code, not the LLM, decides what counts as a finding.

A candidate survives only if:
  1. its passage_id is one of the clean passages shown to the model this round,
  2. its quote is an exact substring of that passage (after whitespace + typographic-quote normalization,
     a 1:1 character mapping, so the stored quote is cut from the filing text itself),
  3. the quote actually names the other side (the target, or for the target's own filing, the party),
  4. the filing date is inside the requested window,
  5. it is not suppressed by a stored correction (F3), and not a duplicate.
The exposed company must resolve to a CIK, or it is marked `unresolved` / `undisclosed`. Never guessed.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from datetime import date
from typing import Literal

from pydantic import BaseModel

from scout.agent.schemas import Candidate, Relationship
from scout.edgar.companies import Company, mask_collisions, norm_name
from scout.edgar.sections import Passage, normalize_ws

# CAPMAP:G1:start
_CANON = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-", "\n": " "})
FLIP: dict[str, Relationship] = {
    "supplier": "customer",
    "customer": "supplier",
    "competitor": "competitor",
    "partner": "partner",
}
_ANON = re.compile(
    r"^(customer|supplier|vendor|distributor|partner|client|company|foundry|manufacturer)\s*[a-z0-9]?$"
    r"|^(a|an|one|our|certain|two|three|several)\s",
    re.I,
)


# What the quote must say for each claimed role of the counterparty (as the filer describes it).
RELATION_CUES: dict[str, re.Pattern[str]] = {
    "supplier": re.compile(
        r"suppl|foundr|manufactur|fabricat|wafer|purchas|sourc|vendor|depend|\brel(y|ies|iance|ied)\b|outsourc"
        r"|produc|\bbuy|procure|capacity|license[ds]? from",
        re.I,
    ),
    "customer": re.compile(
        r"customer|client|revenue|\bsales\b|\bsell|\bsold\b|\bship|provid|\bserv(e|es|ed|ing)\b"
        r"|purchases? (from|of) our|orders? from|accounted for|to power|deliver",
        re.I,
    ),
    "competitor": re.compile(r"compet|rival", re.I),
    "partner": re.compile(
        r"partner|alliance|joint|collaborat|agreement|venture|cooperat|licens|co-develop|together|co-own"
        r"|\bown(s|ing|ed)?\b[^.]{0,40}\d+\s?%|\d+\s?% (owned|stake|interest)|equity (stake|interest)",
        re.I,
    ),
}


def canon(text: str) -> str:
    return normalize_ws(text).translate(_CANON)


class PassageMeta(BaseModel):
    """What we know about a passage from EDGAR metadata, not from the model."""

    passage: Passage
    accession: str
    doc_url: str
    form: str
    filing_date: date
    filer_cik: str
    filer_name: str


class Finding(BaseModel):
    target_cik: str
    target_name: str
    exposed_company: str
    exposed_cik: str | None
    exposed_status: Literal["resolved", "unresolved", "undisclosed"]
    target_role: Relationship  # "<target> is a <target_role> of <exposed_company>"
    quote: str  # cut from the stored passage text, not the model's copy
    passage_id: str
    accession: str
    doc_url: str
    form: str
    filing_date: date
    filer_cik: str
    filer_name: str


class Drop(BaseModel):
    reason: str
    company: str
    counterparty: str
    quote: str
    passage_id: str
    memory_key: str | None = None


Resolver = Callable[[str], Company | None]


def _mentions(text_c: str, names: Iterable[str]) -> bool:
    low = text_c.lower()
    for n in names:
        n = n.strip().lower()
        if len(n) >= 3 and re.search(r"(?<![a-z0-9])" + re.escape(n) + r"(?![a-z0-9])", low):
            return True
    return False


def find_quote(quote: str, passage_text: str) -> str | None:
    """Return the passage's own text for the quote, or None if it is not an exact substring."""
    q = re.sub(r"\s+", " ", canon(quote)).strip().strip('"').strip()
    if len(q) < 20:
        return None
    pc = canon(passage_text)
    i = pc.find(q)
    if i < 0:
        return None
    # canon() is 1:1 per character on already-normalized text, so offsets carry over.
    return normalize_ws(passage_text)[i : i + len(q)]


def verify_candidates(
    cands: Iterable[Candidate],
    *,
    passages: dict[str, PassageMeta],
    target: Company,
    target_names: list[str],
    window: tuple[date, date],
    resolve: Resolver,
    suppressed: set[tuple[str, str]] | None = None,
    seen: set[tuple[str, str, str]] | None = None,
    collisions: list[str] | None = None,
) -> tuple[list[Finding], list[Drop]]:
    """suppressed: {(norm exposed name or cik, target_role)} from 'wrong' corrections (newest wins upstream).
    seen: dedupe keys across rounds, updated in place."""
    suppressed = suppressed or set()
    seen = seen if seen is not None else set()
    kept: list[Finding] = []
    drops: list[Drop] = []

    def drop(c: Candidate, reason: str, key: str | None = None) -> None:
        drops.append(
            Drop(
                reason=reason,
                company=c.company_name,
                counterparty=c.counterparty_name,
                quote=c.quote[:300],
                passage_id=c.passage_id,
                memory_key=key,
            )
        )

    for c in cands:
        meta = passages.get(c.passage_id)
        if meta is None:
            drop(c, "unknown_passage")
            continue
        quote = find_quote(c.quote, meta.passage.text)
        if quote is None:
            drop(c, "quote_not_in_passage")
            continue
        if not (window[0] <= meta.filing_date <= window[1]):
            drop(c, "outside_window")
            continue

        own_filing = meta.filer_cik == target.cik
        qc = canon(quote)
        if own_filing:
            # Target's own filing: the other party is the counterparty the model named.
            other, role_of_other = c.counterparty_name, c.relationship_type
            if norm_name(other) in {norm_name(n) for n in target_names}:
                other, role_of_other = c.company_name, FLIP[c.relationship_type]
            target_role = FLIP[role_of_other]
            undisclosed = c.undisclosed or bool(_ANON.match(other.strip()))
            if not undisclosed and not _mentions(qc, [other]):
                drop(c, "quote_does_not_name_party")
                continue
            exposed_name = other
        else:
            # Someone else's filing: the exposed company is the filer (EDGAR metadata, not the model),
            # and the quote must name the target.
            # Mentions of other registrants that share the name (Owens Corning) do not count.
            if not _mentions(mask_collisions(qc, collisions or []), target_names):
                drop(c, "quote_does_not_name_target")
                continue
            names_target = norm_name(c.counterparty_name) in {norm_name(n) for n in target_names} or _mentions(
                canon(c.counterparty_name), target_names
            )
            if not names_target:
                drop(c, "counterparty_is_not_target")
                continue
            target_role = c.relationship_type  # counterparty (target) is <type> of the filer
            exposed_name = meta.filer_name
            undisclosed = False
            role_of_other = c.relationship_type

        # The quote must use language that fits the claimed relationship. This catches direction errors
        # (a foundry agreement labeled "customer") that the substring check cannot see.
        if not RELATION_CUES[role_of_other].search(qc):
            drop(c, "relationship_not_in_quote")
            continue

        if undisclosed:
            exposed_cik, status = None, "undisclosed"
        elif not own_filing:
            exposed_cik, status = meta.filer_cik, "resolved"
        else:
            hit = resolve(exposed_name)
            exposed_cik, status = (hit.cik, "resolved") if hit else (None, "unresolved")

        hit_key = next(
            (k for k in (exposed_cik, norm_name(exposed_name)) if k and (k, target_role) in suppressed), None
        )
        if hit_key is not None:
            drop(c, "memory_correction", hit_key)
            continue
        key = (exposed_cik or norm_name(exposed_name), target_role, meta.accession)
        if key in seen:
            drop(c, "duplicate")
            continue
        seen.add(key)
        kept.append(
            Finding(
                target_cik=target.cik,
                target_name=target.title,
                exposed_company=exposed_name,
                exposed_cik=exposed_cik,
                exposed_status=status,
                target_role=target_role,
                quote=quote,
                passage_id=c.passage_id,
                accession=meta.accession,
                doc_url=meta.doc_url,
                form=meta.form,
                filing_date=meta.filing_date,
                filer_cik=meta.filer_cik,
                filer_name=meta.filer_name,
            )
        )
    return kept, drops


# CAPMAP:G1:end
