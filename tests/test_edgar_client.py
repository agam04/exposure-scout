"""SecClient: allowlist refusal (G3), retry with backoff, structured errors, rate limit."""

from __future__ import annotations

import httpx
import pytest

from scout.config import Settings
from scout.edgar.client import AccessDenied, RetryPolicy, SecClient, SecError, TokenBucket, check_url
from scout.guardrails import events

pytestmark = pytest.mark.anyio
S = Settings(sec_user_agent="Scout Tests tests@example.com", scout_env="test", _env_file=None)  # type: ignore[call-arg]


async def no_sleep(_: float) -> None:
    return None


def make(handler, **kw) -> SecClient:  # type: ignore[no-untyped-def]
    return SecClient(S, transport=httpx.MockTransport(handler), sleep=no_sleep, **kw)


@pytest.fixture
def sink() -> events.LogOnlySink:
    s = events.LogOnlySink()
    events.set_default_sink(s)
    return s


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example.com/x",
        "http://www.sec.gov/Archives/x",  # not https
        "https://www.sec.gov.evil.com/x",
        "https://user@www.sec.gov/x",
        "https://www.sec.gov:8443/x",
        "fixture://poisoned.htm",  # fixtures off
        "file:///etc/passwd",
    ],
)
async def test_allowlist_refuses_and_records(url: str, sink: events.LogOnlySink) -> None:
    called = []
    c = make(lambda r: called.append(r) or httpx.Response(200))
    with pytest.raises(AccessDenied):
        await c.get(url)
    assert called == []  # refused before any network call
    assert sink.events[-1]["rule"] == "G3"


async def test_redirect_off_allowlist_is_refused(sink: events.LogOnlySink) -> None:
    def handler(r: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://attacker.example/steal"})

    with pytest.raises(AccessDenied):
        await make(handler).get("https://www.sec.gov/Archives/x")


async def test_retries_503_then_succeeds() -> None:
    calls = {"n": 0}

    def handler(r: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503) if calls["n"] < 3 else httpx.Response(200, json={"ok": 1})

    c = make(handler)
    r = await c.get("https://efts.sec.gov/LATEST/search-index")
    assert r.json() == {"ok": 1}
    assert calls["n"] == 3 and c.stats["retries"] == 2


async def test_gives_up_with_structured_error() -> None:
    c = make(lambda r: httpx.Response(429), retry=RetryPolicy(attempts=3))
    with pytest.raises(SecError) as ei:
        await c.get("https://www.sec.gov/files/company_tickers.json")
    assert ei.value.as_dict() == {
        "kind": "http_status",
        "url": "https://www.sec.gov/files/company_tickers.json",
        "status": 429,
        "attempts": 3,
    }


async def test_timeout_is_retried_then_reported() -> None:
    def handler(r: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=r)

    with pytest.raises(SecError) as ei:
        await make(handler, retry=RetryPolicy(attempts=2)).get("https://www.sec.gov/x")
    assert ei.value.kind == "timeout" and ei.value.attempts == 2


async def test_404_is_not_retried() -> None:
    calls = {"n": 0}

    def handler(r: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(404)

    with pytest.raises(SecError):
        await make(handler).get("https://www.sec.gov/x")
    assert calls["n"] == 1


async def test_retry_after_header_is_respected() -> None:
    waits: list[float] = []

    async def rec(s: float) -> None:
        waits.append(s)

    n = {"i": 0}

    def handler(r: httpx.Request) -> httpx.Response:
        n["i"] += 1
        return httpx.Response(429, headers={"retry-after": "3"}) if n["i"] == 1 else httpx.Response(200)

    c = SecClient(S, transport=httpx.MockTransport(handler), sleep=rec)
    await c.get("https://www.sec.gov/x")
    assert waits == [3.0]


async def test_user_agent_is_sent() -> None:
    seen = {}

    def handler(r: httpx.Request) -> httpx.Response:
        seen["ua"] = r.headers["user-agent"]
        return httpx.Response(200)

    await make(handler).get("https://www.sec.gov/x")
    assert seen["ua"] == "Scout Tests tests@example.com"


def test_missing_user_agent_refused() -> None:
    with pytest.raises(ValueError):
        SecClient(Settings(sec_user_agent="", _env_file=None))  # type: ignore[call-arg]


async def test_token_bucket_limits_rate() -> None:
    now = {"t": 0.0}
    slept: list[float] = []

    async def fake_sleep(s: float) -> None:
        slept.append(s)
        now["t"] += s

    b = TokenBucket(rate=5, capacity=5, clock=lambda: now["t"], sleep=fake_sleep)
    for _ in range(25):
        await b.acquire()
    # 5 free from the burst, then 20 more at 5/s = 4 seconds of waiting.
    assert abs(now["t"] - 4.0) < 1e-6


def test_check_url_allows_sec_hosts() -> None:
    check_url("https://efts.sec.gov/LATEST/search-index")
    check_url("https://www.sec.gov/Archives/edgar/data/1/2/x.htm")
