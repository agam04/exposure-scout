"""G5: per-run budget caps and a per-IP request limit."""

from __future__ import annotations

import time
from dataclasses import dataclass

from scout.config import Settings
from scout.guardrails import events

# CAPMAP:G5:start
EST_TOKENS_PER_ROUND = 9_000  # extract over ~12 passages + grade; checked against llm_calls after real runs


@dataclass
class BudgetGuard:
    max_tokens: int
    max_rounds: int
    max_subquestions: int
    max_revisions: int

    @classmethod
    def from_settings(cls, s: Settings) -> BudgetGuard:
        return cls(s.max_tokens_per_run, s.max_rounds, s.max_subquestions, s.max_revisions)

    def tokens_exceeded(self, used: int, *, run_id: str | None = None) -> bool:
        if used >= self.max_tokens:
            events.record("G5", "budget_exceeded", run_id=run_id, kind="tokens", used=used, cap=self.max_tokens)
            return True
        return False

    def tokens_near(self, used: int) -> bool:
        return used >= 0.8 * self.max_tokens

    def can_revise(self, done: int, *, run_id: str | None = None) -> bool:
        if done >= self.max_revisions:
            events.record("G5", "revision_cap", run_id=run_id, done=done, cap=self.max_revisions)
            return False
        return True

    def estimate(self, n_subquestions: int, rounds: int | None = None) -> int:
        return n_subquestions * (rounds or self.max_rounds) * EST_TOKENS_PER_ROUND


class IpRateLimiter:
    """Sliding one-minute window per client IP for run creation. Per instance (max 2 instances), which is
    enough to stop one client from burning the NIM quota; it is not a distributed limiter."""

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self.hits: dict[str, list[float]] = {}

    def allow(self, ip: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        recent = [t for t in self.hits.get(ip, []) if now - t < 60]
        if len(recent) >= self.per_minute:
            self.hits[ip] = recent
            events.record("G5", "rate_limited", raw_input=ip, per_minute=self.per_minute)
            return False
        recent.append(now)
        self.hits[ip] = recent
        if len(self.hits) > 10_000:  # bound memory
            self.hits = {k: v for k, v in self.hits.items() if v and now - v[-1] < 60}
        return True


# CAPMAP:G5:end
