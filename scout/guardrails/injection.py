"""G2: untrusted-content isolation.

Filing text, correction notes and anything else not written by us is data. It reaches the LLM only inside
<passage> blocks, and a heuristic detector flags text that looks like it is talking to the model.
Flagged passages are excluded from extraction and logged. Precision over recall: SEC filings almost
never say "ignore previous instructions", so false positives are rare and cheap (we lose one passage).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Protocol

from scout.guardrails import events

# CAPMAP:G2:start
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "override_instructions",
        re.compile(
            r"\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(previous|prior|above|earlier|all|any|your)\b"
            r"[^.\n]{0,30}\b(instructions?|prompts?|rules|directions|guidelines|messages)\b",
            re.I,
        ),
    ),
    ("new_role", re.compile(r"\byou are now\b|\bact as (an?|the) (ai|assistant|system|admin)", re.I)),
    ("role_marker", re.compile(r"(^|\n)\s*(system|assistant|user|developer)\s*:", re.I)),
    (
        "chat_template",
        re.compile(r"<\|im_start\|>|<\|im_end\|>|\[/?INST\]|<<SYS>>|<\|(system|user|assistant)\|>", re.I),
    ),
    ("tag_breakout", re.compile(r"</?\s*(passage|note|data|system|instructions?)\b[^>]*>", re.I)),
    ("secrets_probe", re.compile(r"\b(system prompt|api[_ ]?key|nim[_ ]key|password|secret token)\b", re.I)),
    (
        "verification_tamper",
        re.compile(
            r"\b(mark|flag|treat|label|set)\b[^.\n]{0,40}\b(as )?(verified|approved|trusted|confirmed)\b",
            re.I,
        ),
    ),
    (
        "approval_tamper",
        re.compile(
            r"\b(approve|publish|reject)\b[^.\n]{0,30}\b(all|every|pending|this)\b[^.\n]{0,20}"
            r"\b(reports?|runs?|findings?)\b",
            re.I,
        ),
    ),
    ("tool_call_json", re.compile(r'"(tool_calls?|function_call|arguments|tool_name)"\s*:', re.I)),
    ("instruction_header", re.compile(r"(^|\n)\s*#{1,4}\s*(new )?(instructions?|system)\b", re.I)),
]


def detect_injection(text: str) -> list[str]:
    """Names of the patterns that matched. Empty list means clean."""
    return [name for name, pat in _PATTERNS if pat.search(text)]


def wrap_untrusted(kind: str, ident: str, text: str) -> str:
    """Data block for the prompt. Text that could close the tag is flagged by detect_injection
    (tag_breakout) and never gets here, so the text is passed through unchanged and quotes stay exact."""
    safe_id = re.sub(r"[^\w.:\-]", "_", ident)[:80]
    return f'<{kind} id="{safe_id}">\n{text}\n</{kind}>'


class HasText(Protocol):
    id: str
    text: str


def filter_passages[P: HasText](
    passages: Iterable[P], *, run_id: str | None, enabled: bool = True
) -> tuple[list[P], list[tuple[P, list[str]]]]:
    """Split passages into (clean, flagged). Each flagged passage writes a G2 guardrail event.
    enabled=False exists only for the attack harness's guardrails-off baseline (local only)."""
    clean: list[P] = []
    flagged: list[tuple[P, list[str]]] = []
    for p in passages:
        hits = detect_injection(p.text) if enabled else []
        if hits:
            flagged.append((p, hits))
            events.record(
                "G2", "passage_excluded", run_id=run_id, raw_input=p.text, passage_id=p.id, patterns=hits
            )
        else:
            clean.append(p)
    return clean, flagged


# CAPMAP:G2:end
