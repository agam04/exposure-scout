"""Test doubles. Used only by unit tests; no app or demo code path imports this module."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
from pydantic import BaseModel

from scout.llm.nim import LlmError, Result

FAKE_DOCS: dict[str, str] = {}


def efts(hits: list[tuple[str, str, str, str, str]]) -> dict[str, Any]:
    """hits: (accession, filename, cik, company, file_date)"""
    return {
        "hits": {
            "total": {"value": len(hits)},
            "hits": [
                {
                    "_id": f"{a}:{fn}",
                    "_source": {
                        "ciks": [cik],
                        "display_names": [f"{co}  (CIK {cik})"],
                        "file_date": fd,
                        "form": "10-K",
                        "file_type": "10-K",
                    },
                }
                for a, fn, cik, co, fd in hits
            ],
        }
    }


def sec_transport(search: Callable[[str], dict[str, Any]], docs: dict[str, str]) -> httpx.MockTransport:
    def handler(r: httpx.Request) -> httpx.Response:
        if r.url.host == "efts.sec.gov":
            return httpx.Response(200, json=search(r.url.params["q"]))
        name = r.url.path.rsplit("/", 1)[-1]
        if name in docs:
            return httpx.Response(200, text=docs[name])
        return httpx.Response(404)

    return httpx.MockTransport(handler)


class ScriptedLLM:
    """Returns scripted outputs per node, in order, and records every prompt it was shown."""

    def __init__(self, script: dict[str, list[dict[str, Any]]], tokens_per_call: int = 120) -> None:
        self.script = {k: list(v) for k, v in script.items()}
        self.tokens_per_call = tokens_per_call
        self.seen: list[tuple[str, list[dict[str, str]]]] = []

    async def structured(self, node, messages, schema, *, run_id=None, model=None, mode=None):  # type: ignore[no-untyped-def]
        self.seen.append((node, messages))
        if not self.script.get(node):
            # Same failure the real client raises when a reply does not fit the schema.
            raise LlmError("schema", "fake", msg=f"no scripted reply for {node}")
        value = schema.model_validate(self.script[node].pop(0))
        assert isinstance(value, BaseModel)
        t = self.tokens_per_call
        return Result(value, "fake", False, t - t // 6, t // 6, 1, False)

    def prompts_for(self, node: str) -> str:
        return "\n".join(json.dumps(m) for n, ms in self.seen if n == node for m in ms)
