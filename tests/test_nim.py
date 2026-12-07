"""NIM client plumbing with a fake HTTP transport (unit tests only; no demo path uses this)."""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import BaseModel

from scout.config import Settings
from scout.llm.nim import LlmError, MemoryCallLogger, NimClient, extract_json

pytestmark = pytest.mark.anyio


class Out(BaseModel):
    answer: str
    n: int


def settings(**kw) -> Settings:  # type: ignore[no-untyped-def]
    base = dict(
        nim_api_key="k",
        model_extract="primary/m",
        model_backup="backup/m",
        scout_env="test",
        _env_file=None,
    )
    base.update(kw)
    return Settings(**base)  # type: ignore[arg-type]


def reply(content: str, tin: int = 10, tout: int = 5) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": tin, "completion_tokens": tout},
        },
    )


def client(handler, **kw) -> tuple[NimClient, MemoryCallLogger]:  # type: ignore[no-untyped-def]
    logger = MemoryCallLogger()
    return NimClient(settings(**kw), transport=httpx.MockTransport(handler), call_logger=logger), logger


async def test_sends_schema_via_nvext_and_parses() -> None:
    seen: dict[str, object] = {}

    def h(r: httpx.Request) -> httpx.Response:
        seen.update(json.loads(r.content))
        seen["auth"] = r.headers["authorization"]
        return reply('{"answer": "ok", "n": 2}')

    c, logger = client(h, nim_structured_mode="nvext")
    res = await c.structured("extract", [{"role": "user", "content": "x"}], Out, run_id="r1")
    assert res.value == Out(answer="ok", n=2) and not res.is_backup and res.tokens_in == 10
    assert seen["model"] == "primary/m" and seen["auth"] == "Bearer k"
    assert seen["nvext"]["guided_json"]["properties"]["n"]["type"] == "integer"  # type: ignore[index]
    assert [(r.node, r.model, r.ok, r.run_id) for r in logger.records] == [("extract", "primary/m", True, "r1")]


async def test_response_format_mode() -> None:
    seen: dict[str, object] = {}

    def h(r: httpx.Request) -> httpx.Response:
        seen.update(json.loads(r.content))
        return reply('{"answer": "ok", "n": 1}')

    c, _ = client(h, nim_structured_mode="response_format")
    await c.structured("extract", [{"role": "user", "content": "x"}], Out)
    assert seen["response_format"]["type"] == "json_schema" and "nvext" not in seen  # type: ignore[index]


async def test_backup_on_429_and_both_calls_logged() -> None:
    def h(r: httpx.Request) -> httpx.Response:
        model = json.loads(r.content)["model"]
        return httpx.Response(429) if model == "primary/m" else reply('{"answer": "b", "n": 0}')

    c, logger = client(h)
    res = await c.structured("extract", [{"role": "user", "content": "x"}], Out)
    assert res.is_backup and res.model == "backup/m"
    assert [(r.model, r.ok, r.error, r.is_backup) for r in logger.records] == [
        ("primary/m", False, "http_429", False),
        ("backup/m", True, None, True),
    ]


async def test_400_does_not_fall_back() -> None:
    c, logger = client(lambda r: httpx.Response(400))
    with pytest.raises(LlmError) as ei:
        await c.structured("extract", [{"role": "user", "content": "x"}], Out)
    assert ei.value.status == 400 and len(logger.records) == 1


async def test_timeout_falls_back() -> None:
    def h(r: httpx.Request) -> httpx.Response:
        if json.loads(r.content)["model"] == "primary/m":
            raise httpx.ReadTimeout("slow", request=r)
        return reply('{"answer": "b", "n": 0}')

    c, logger = client(h)
    assert (await c.structured("extract", [{"role": "user", "content": "x"}], Out)).is_backup
    assert logger.records[0].error == "timeout"


async def test_invalid_output_gets_one_repair_then_fails() -> None:
    replies = iter(['{"answer": "x"}', '{"answer": "x", "n": 3}'])
    c, logger = client(lambda r: reply(next(replies)))
    res = await c.structured("extract", [{"role": "user", "content": "x"}], Out)
    assert res.repaired and res.value.n == 3 and res.tokens_in == 20 and len(logger.records) == 2

    c2, _ = client(lambda r: reply("not json at all"))
    with pytest.raises(LlmError) as ei:
        await c2.structured("extract", [{"role": "user", "content": "x"}], Out)
    assert ei.value.kind == "schema"


def test_extract_json_handles_think_and_fences() -> None:
    assert extract_json('<think>{"no": 1}</think>Sure:\n```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Here you go {"a": {"b": 2}} thanks') == {"a": {"b": 2}}
    with pytest.raises(ValueError):
        extract_json("nothing")


def test_missing_key_is_refused() -> None:
    with pytest.raises(LlmError):
        NimClient(Settings(nim_api_key=None, _env_file=None))  # type: ignore[call-arg]


async def test_default_mode_is_response_format() -> None:
    seen: dict[str, object] = {}

    def h(r: httpx.Request) -> httpx.Response:
        seen.update(json.loads(r.content))
        return reply('{"answer": "ok", "n": 1}')

    c, _ = client(h)
    await c.structured("extract", [{"role": "user", "content": "x"}], Out)
    assert "response_format" in seen and "nvext" not in seen and seen["max_tokens"] == 8192


async def test_truncated_reply_falls_back_and_is_logged() -> None:
    def h(r: httpx.Request) -> httpx.Response:
        if json.loads(r.content)["model"] == "primary/m":
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": '{"ans'}, "finish_reason": "length"}],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 8192},
                },
            )
        return reply('{"answer": "b", "n": 0}')

    c, logger = client(h)
    res = await c.structured("extract", [{"role": "user", "content": "x"}], Out)
    assert res.is_backup
    assert (logger.records[0].error, logger.records[0].tokens_out) == ("truncated", 8192)


def truncated(tin: int = 50, tout: int = 8192) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": '{"ans'}, "finish_reason": "length"}],
            "usage": {"prompt_tokens": tin, "completion_tokens": tout},
        },
    )


async def test_failed_attempt_tokens_count_toward_budget() -> None:
    # Eval run 2026-12-07: two truncated calls spent 21,648 tokens that the run total (G5) never saw.
    c, _ = client(
        lambda r: truncated() if json.loads(r.content)["model"] == "primary/m" else reply('{"answer": "b", "n": 0}')
    )
    res = await c.structured("extract", [{"role": "user", "content": "x"}], Out)
    assert res.is_backup and res.failed_tokens == 50 + 8192 and res.tokens == 15 + 50 + 8192

    c2, _ = client(lambda r: truncated())  # primary and backup both truncated
    with pytest.raises(LlmError) as ei:
        await c2.structured("extract", [{"role": "user", "content": "x"}], Out)
    assert ei.value.kind == "truncated" and ei.value.tokens == 2 * (50 + 8192)

    c3, _ = client(lambda r: reply("not json at all"))  # schema failure after one repair
    with pytest.raises(LlmError) as ei3:
        await c3.structured("extract", [{"role": "user", "content": "x"}], Out)
    assert ei3.value.kind == "schema" and ei3.value.tokens == 2 * 15
