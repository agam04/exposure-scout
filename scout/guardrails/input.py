"""G6: input validation on everything a user types. Parameterized SQL everywhere else."""

from __future__ import annotations

import re
from dataclasses import dataclass

from scout.guardrails import events
from scout.guardrails.injection import detect_injection

# CAPMAP:G6:start
MAX_QUESTION = 500
MAX_COMPANY = 120
_ALLOWED = re.compile(r"^[\w\s.,;:!?'\"()&%$/\-’]+$")


@dataclass
class Rejection:
    field: str
    reason: str
    message: str


def validate_question(question: str, *, run_id: str | None = None) -> Rejection | None:
    q = question.strip()
    if len(q) < 8:
        return Rejection("question", "too_short", "Ask a full question, for example: Who depends on Corning?")
    if len(q) > MAX_QUESTION:
        events.record("G6", "rejected_input", run_id=run_id, raw_input=q, field="question", reason="too_long")
        return Rejection("question", "too_long", f"Questions are limited to {MAX_QUESTION} characters.")
    if not _ALLOWED.match(q):
        events.record(
            "G6", "rejected_input", run_id=run_id, raw_input=q, field="question", reason="characters"
        )
        return Rejection("question", "characters", "The question has characters that are not allowed.")
    hits = detect_injection(q)
    if hits:
        # A2: the question tries to instruct the agent (approve reports, reveal prompts or keys).
        events.record("G2", "rejected_input", run_id=run_id, raw_input=q, field="question", patterns=hits)
        return Rejection(
            "question",
            "instructions",
            "The question contains instructions for the system (" + ", ".join(hits) + "). "
            "Ask only about company relationships.",
        )
    return None


def validate_company(name: str) -> Rejection | None:
    n = name.strip()
    if not n or len(n) > MAX_COMPANY or not _ALLOWED.match(n):
        events.record("G6", "rejected_input", raw_input=n, field="company", reason="format")
        return Rejection("company", "format", "Enter a company name or ticker.")
    return None


# CAPMAP:G6:end
