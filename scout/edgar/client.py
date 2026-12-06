"""Our own SEC client. One per process. G3: host allowlist, token-bucket rate limit, timeouts,
retry with backoff, structured errors. Nothing else in the app talks to sec.gov directly."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from scout.config import Settings, get_settings
from scout.guardrails import events

log = logging.getLogger("scout.edgar")

# CAPMAP:G3:start
ALLOWED_HOSTS = frozenset({"efts.sec.gov", "www.sec.gov"})
FIXTURE_DIR = Path(__file__).resolve().parents[2] / "evals" / "adversarial" / "fixtures"
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


class SecError(Exception):
    """Structured error: callers and logs get kind, url, status and attempts, never a bare traceback."""

    def __init__(self, kind: str, url: str, *, status: int | None = None, attempts: int = 0, msg: str = ""):
        self.kind, self.url, self.status, self.attempts = kind, url, status, attempts
        super().__init__(f"{kind} url={url} status={status} attempts={attempts} {msg}".strip())

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "url": self.url, "status": self.status, "attempts": self.attempts}


class AccessDenied(SecError):
    pass


def check_url(url: str, *, fixtures: bool = False) -> None:
    """G3. https only, allowlisted hosts only. fixture:// only when fixtures are on (local only)."""
    parts = urlsplit(url)
    if parts.scheme == "fixture" and fixtures:
        return
    if parts.scheme != "https" or (parts.hostname or "") not in ALLOWED_HOSTS or parts.username or parts.port:
        events.record("G3", "blocked_url", raw_input=url, host=parts.hostname, scheme=parts.scheme)
        raise AccessDenied("not_allowed", url, msg="host or scheme not on the SEC allowlist")


class TokenBucket:
    """Async token bucket. rate tokens/sec, burst capacity. Clock and sleep injectable for tests."""

    def __init__(
        self,
        rate: float,
        capacity: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if rate <= 0:
            raise ValueError("rate must be > 0")
        self.rate, self.capacity = rate, capacity if capacity is not None else max(1.0, rate)
        self.tokens, self.clock, self.sleep = self.capacity, clock, sleep
        self.updated = clock()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            while True:
                now = self.clock()
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
                self.updated = now
                if self.tokens >= 1 - 1e-9:  # tolerance: float rounding must not stall the loop
                    self.tokens = max(0.0, self.tokens - 1)
                    return
                await self.sleep(max((1 - self.tokens) / self.rate, 1e-3))


@dataclass
class RetryPolicy:
    attempts: int = 4
    base_delay: float = 0.5
    max_delay: float = 8.0

    def delay(self, attempt: int, retry_after: str | None) -> float:
        if retry_after and retry_after.isdigit():
            return min(float(retry_after), self.max_delay)
        backoff: float = min(self.base_delay * 2 ** (attempt - 1), self.max_delay)
        return backoff * (0.5 + random.random() / 2)  # noqa: S311 - jitter, not crypto


class SecClient:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        bucket: TokenBucket | None = None,
        retry: RetryPolicy | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.settings = settings or get_settings()
        ua = self.settings.sec_user_agent.strip()
        if not ua or "@" not in ua:
            raise ValueError("SEC_USER_AGENT must be set to a name and contact email (SEC fair access)")
        # SEC asks for at most 10 req/s. We stay well under it.
        self.bucket = bucket or TokenBucket(min(self.settings.sec_max_rps, 8.0))
        self.retry = retry or RetryPolicy()
        self.sleep = sleep
        self.fixtures = self.settings.scout_fixtures == "on" and self.settings.scout_env == "local"
        self.http = httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(20.0, connect=5.0),
            headers={"User-Agent": ua, "Accept-Encoding": "gzip, deflate"},
            follow_redirects=False,  # redirects are followed by hand so each hop passes the allowlist
        )
        self.stats = {"requests": 0, "retries": 0, "errors": 0}

    async def aclose(self) -> None:
        await self.http.aclose()

    async def get(self, url: str, params: dict[str, str] | None = None) -> httpx.Response:
        check_url(url, fixtures=self.fixtures)
        if url.startswith("fixture://"):
            return self._fixture(url)
        for attempt in range(1, self.retry.attempts + 1):
            await self.bucket.acquire()
            self.stats["requests"] += 1
            try:
                resp = await self.http.get(url, params=params)
            except (httpx.TimeoutException, httpx.TransportError) as e:
                if attempt == self.retry.attempts:
                    self.stats["errors"] += 1
                    kind = "timeout" if isinstance(e, httpx.TimeoutException) else "transport"
                    raise SecError(kind, url, attempts=attempt, msg=type(e).__name__) from e
                self.stats["retries"] += 1
                await self.sleep(self.retry.delay(attempt, None))
                continue
            if resp.is_redirect:
                nxt = urljoin(url, resp.headers.get("location", ""))
                check_url(nxt)
                url, params = nxt, None
                continue
            if resp.status_code in RETRY_STATUS and attempt < self.retry.attempts:
                self.stats["retries"] += 1
                log.info("sec retry", extra={"status": resp.status_code, "attempt": attempt, "url": url})
                await self.sleep(self.retry.delay(attempt, resp.headers.get("retry-after")))
                continue
            if resp.status_code >= 400:
                self.stats["errors"] += 1
                raise SecError("http_status", url, status=resp.status_code, attempts=attempt)
            return resp
        self.stats["errors"] += 1
        raise SecError("redirect_loop", url, attempts=self.retry.attempts)

    def _fixture(self, url: str) -> httpx.Response:
        name = Path(urlsplit(url).netloc + urlsplit(url).path).name
        path = FIXTURE_DIR / name
        if not path.is_file():
            raise SecError("fixture_missing", url)
        return httpx.Response(200, content=path.read_bytes(), request=httpx.Request("GET", url))


# CAPMAP:G3:end
