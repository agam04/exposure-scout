"""Filing HTML -> normalized text -> relevant sections -> passages with character offsets.

Pure functions, no I/O. Offsets index into the normalized text, so a quote can be checked later as an
exact substring of a stored passage (G1)."""

from __future__ import annotations

import re
from html.parser import HTMLParser

from pydantic import BaseModel

_BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section", "td"}
_SKIP = {"script", "style", "head", "title", "ix:header"}


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP:
            self.skip += 1
        elif tag in _BLOCK:
            self.out.append(" " if tag == "td" else "\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in _BLOCK and tag != "td":
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.out.append(data)


def normalize_ws(text: str) -> str:
    """The single whitespace rule shared by passages and the G1 quote check."""
    text = text.replace(" ", " ").replace("​", "")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def html_to_text(html: str) -> str:
    if "<" not in html[:2000]:
        return normalize_ws(html)  # plain-text filings
    p = _TextParser()
    p.feed(html)
    p.close()
    return normalize_ws("".join(p.out))


class Section(BaseModel):
    name: str
    start: int
    end: int


class Passage(BaseModel):
    id: str
    section: str
    start: int
    end: int
    text: str


# 10-K / 10-Q items, and 20-F items for foreign filers.
_ITEM = re.compile(r"(?im)^[ \t]*item[ \t]*(\d{1,2}[a-d]?)\s*[\.:\-–—]?\s*", re.M)
WANTED = {
    "10-K": {"1": "business", "1a": "risk_factors", "7": "mdna"},
    "10-Q": {"2": "mdna", "1a": "risk_factors"},
    "20-F": {"4": "business", "3": "risk_factors", "5": "mdna"},
}
_CONCENTRATION = re.compile(
    r"(?i)(concentration of (credit )?risk|major customers?|significant customers?|sole[- ]source|"
    r"single[- ]source|key suppliers?|principal suppliers?|largest customers?|% of (our )?(total )?"
    r"(net )?(revenue|sales))"
)


MIN_COVERAGE = 0.15
MAX_DOC_CHARS = 700_000


def find_sections(text: str, form: str) -> list[Section]:
    """For each wanted item, pick the occurrence whose span to the next item heading is longest.
    That skips the table of contents, where headings sit a few characters apart."""
    base = form.upper().split("/")[0]
    wanted = WANTED.get(base, WANTED["10-K"])
    heads = [(m.start(), m.group(1).lower()) for m in _ITEM.finditer(text)]
    best: dict[str, tuple[int, int]] = {}
    for i, (pos, item) in enumerate(heads):
        if item not in wanted:
            continue
        end = heads[i + 1][0] if i + 1 < len(heads) else len(text)
        if end - pos > (best[item][1] - best[item][0] if item in best else 0):
            best[item] = (pos, end)
    out = [Section(name=wanted[k], start=s, end=e) for k, (s, e) in best.items() if e - s > 200]
    # Some issuers (Intel, for one) put Item headings only in a cross-reference index. If the items we
    # found cover too little of the filing, keep the whole document instead of a wrong slice.
    if sum(s.end - s.start for s in out) < MIN_COVERAGE * len(text):
        return [Section(name="document", start=0, end=min(len(text), MAX_DOC_CHARS))]
    return sorted(out, key=lambda s: s.start)


def _paragraphs(text: str, start: int, end: int) -> list[tuple[int, int]]:
    spans, pos = [], start
    for m in re.finditer(r"\n+", text[start:end]):
        a, b = pos, start + m.start()
        if b > a:
            spans.append((a, b))
        pos = start + m.end()
    if end > pos:
        spans.append((pos, end))
    return spans


def make_passages(
    key: str, text: str, sections: list[Section], *, target: int = 1500, hard_max: int = 4000
) -> list[Passage]:
    """Merge paragraphs into ~target-char passages. Offsets are exact: text[start:end] == passage.text.
    If no sections were found (unusual layout or an exhibit), fall back to concentration windows."""
    regions: list[tuple[str, int, int]] = [(s.name, s.start, s.end) for s in sections]
    covered = [(s.start, s.end) for s in sections]
    for m in _CONCENTRATION.finditer(text):
        if any(a <= m.start() < b for a, b in covered):
            continue
        a, b = max(0, m.start() - 1200), min(len(text), m.end() + 1200)
        regions.append(("concentration", a, b))
        covered.append((a, b))
    if not regions:
        regions = [("document", 0, min(len(text), 60_000))]

    passages: list[Passage] = []
    for name, rs, re_ in regions:
        cur_s: int | None = None
        cur_e = rs
        for a, b in _paragraphs(text, rs, re_):
            while b - a > hard_max:  # split a giant paragraph at a sentence end
                cut = text.rfind(". ", a, a + hard_max)
                cut = cut + 1 if cut > a else a + hard_max
                if cur_s is not None:
                    passages.append(_p(key, len(passages), name, text, cur_s, cur_e))
                    cur_s = None
                passages.append(_p(key, len(passages), name, text, a, cut))
                a = cut + 1 if text[cut : cut + 1] == " " else cut
            if cur_s is None:
                cur_s, cur_e = a, b
            elif b - cur_s <= target:
                cur_e = b
            else:
                passages.append(_p(key, len(passages), name, text, cur_s, cur_e))
                cur_s, cur_e = a, b
        if cur_s is not None:
            passages.append(_p(key, len(passages), name, text, cur_s, cur_e))
    return [p for p in passages if len(p.text) >= 40]


def _p(key: str, n: int, section: str, text: str, s: int, e: int) -> Passage:
    return Passage(id=f"{key}:{n}", section=section, start=s, end=e, text=text[s:e])
