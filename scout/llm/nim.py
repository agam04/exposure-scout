"""NVIDIA NIM client behind a small interface.

- Model per node from config, one backup model on 429/5xx/timeout.
- Structured output: the schema goes to the server (nvext.guided_json or response_format json_schema,
  set by NIM_STRUCTURED_MODE) AND the reply is always validated with pydantic here. One repair try.
- Every call (including failures and the backup) is logged to llm_calls by the append-only role.
Prompts and replies are never logged: they carry filing text.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import httpx
from pydantic import BaseModel, ValidationError

from scout import db
from scout.config import Settings, get_settings

log = logging.getLogger("scout.llm")
Node = Literal["plan", "extract", "grade", "judge", "revise", "smoke"]
Mode = Literal["nvext", "response_format", "prompt"]
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


class LlmError(Exception):
    def __init__(self, kind: str, model: str, *, status: int | None = None, msg: str = "") -> None:
        self.kind, self.model, self.status = kind, model, status
        # Tokens NIM billed for the failed attempt(s), e.g. a truncated reasoning reply. G5 counts them.
        self.tokens = 0
        super().__init__(f"{kind} model={model} status={status} {msg}".strip())


@dataclass
class CallRecord:
    run_id: str | None
    node: str
    model: str
    is_backup: bool
    tokens_in: int | None
    tokens_out: int | None
    latency_ms: int
    ok: bool
    error: str | None


class CallLogger(Protocol):
    def log(self, rec: CallRecord) -> None: ...


class MemoryCallLogger:
    def __init__(self) -> None:
        self.records: list[CallRecord] = []

    def log(self, rec: CallRecord) -> None:
        self.records.append(rec)
        log.info(
            "llm call",
            extra={"llm": {k: v for k, v in rec.__dict__.items()}},
        )


class DbCallLogger(MemoryCallLogger):
    def log(self, rec: CallRecord) -> None:
        super().log(rec)
        try:
            with db.connect("log") as conn:
                conn.execute(
                    "INSERT INTO llm_calls (run_id, node, model, is_backup, tokens_in, tokens_out,"
                    " latency_ms, ok, error) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        rec.run_id,
                        rec.node,
                        rec.model,
                        rec.is_backup,
                        rec.tokens_in,
                        rec.tokens_out,
                        rec.latency_ms,
                        rec.ok,
                        rec.error,
                    ),
                )
        except Exception as e:  # noqa: BLE001 - never fail a run because the log insert failed
            log.error("llm_calls insert failed: %s", type(e).__name__)


@dataclass
class Result[T: BaseModel]:
    value: T
    model: str
    is_backup: bool
    tokens_in: int
    tokens_out: int
    latency_ms: int
    repaired: bool
    failed_tokens: int = 0  # spent on failed attempts before this reply (e.g. primary truncated)

    @property
    def tokens(self) -> int:
        """Everything this call cost, including failed attempts. This is what G5 adds up."""
        return self.tokens_in + self.tokens_out + self.failed_tokens


_THINK = re.compile(r"<think>.*?</think>", re.S)
_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def extract_json(content: str) -> Any:
    """Models wrap JSON in think blocks, code fences or prose. Take the first JSON object we can parse."""
    text = _THINK.sub("", content).strip()
    m = _FENCE.search(text)
    if m:
        text = m.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start : i + 1])
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    raise ValueError("no JSON object in model output")


class NimClient:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        call_logger: CallLogger | None = None,
    ) -> None:
        self.s = settings or get_settings()
        if self.s.nim_api_key is None or not self.s.nim_api_key.get_secret_value():
            raise LlmError("no_api_key", "-", msg="NIM_API_KEY is not set")
        self.http = httpx.AsyncClient(
            transport=transport,
            base_url=self.s.nim_base_url,
            timeout=httpx.Timeout(self.s.llm_timeout_s, connect=5.0),
            headers={"Authorization": f"Bearer {self.s.nim_api_key.get_secret_value()}"},
        )
        self.calls = call_logger or (DbCallLogger() if self.s.database_url_log else MemoryCallLogger())

    async def aclose(self) -> None:
        await self.http.aclose()

    def model_for(self, node: Node) -> str:
        m = {
            "plan": self.s.model_plan,
            "revise": self.s.model_plan,
            "extract": self.s.model_extract,
            "grade": self.s.model_grade,
            "judge": self.s.model_grade,
            "smoke": self.s.model_extract,
        }[node]
        if not m:
            raise LlmError("no_model", "-", msg=f"no model configured for node {node}")
        return m

    def _body(self, model: str, messages: list[dict[str, str]], schema: type[BaseModel], mode: Mode) -> dict[str, Any]:
        js = schema.model_json_schema()
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": self.s.llm_temperature,
            "max_tokens": self.s.llm_max_output_tokens,
        }
        if mode == "nvext":
            body["nvext"] = {"guided_json": js}
        elif mode == "response_format":
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": schema.__name__, "schema": js},
            }
        else:  # prompt only: schema in the system message, validation still enforced below
            body["messages"] = [
                {
                    "role": "system",
                    "content": "Reply with one JSON object matching this schema:\n" + json.dumps(js),
                },
                *messages,
            ]
        return body

    async def _post(
        self, node: str, model: str, body: dict[str, Any], run_id: str | None, is_backup: bool
    ) -> tuple[str, int, int, int]:
        t0 = time.perf_counter()
        status: int | None = None
        try:
            r = await self.http.post("/chat/completions", json=body)
            status = r.status_code
            if r.status_code >= 400:
                raise LlmError("http_status", model, status=r.status_code)
            data = r.json()
            choice = data["choices"][0]
            content = choice["message"].get("content") or ""
            usage = data.get("usage") or {}
            tin, tout = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
            if choice.get("finish_reason") == "length":
                # Out of output tokens (usually spent on reasoning). A repair prompt would hit the same wall.
                err = LlmError("truncated", model, msg=f"completion_tokens={tout}")
                err.tokens = tin + tout
                raise err
        except httpx.TimeoutException as e:
            self._log(run_id, node, model, is_backup, None, None, t0, False, "timeout")
            raise LlmError("timeout", model) from e
        except httpx.TransportError as e:
            self._log(run_id, node, model, is_backup, None, None, t0, False, "transport")
            raise LlmError("transport", model) from e
        except LlmError as e:
            if e.kind == "truncated":
                self._log(run_id, node, model, is_backup, tin, tout, t0, False, "truncated")
            else:
                self._log(run_id, node, model, is_backup, None, None, t0, False, f"http_{status}")
            raise e
        except (KeyError, IndexError, ValueError) as e:
            self._log(run_id, node, model, is_backup, None, None, t0, False, "bad_response")
            raise LlmError("bad_response", model, status=status) from e
        ms = self._log(run_id, node, model, is_backup, tin, tout, t0, True, None)
        return content, tin, tout, ms

    def _log(
        self,
        run_id: str | None,
        node: str,
        model: str,
        is_backup: bool,
        tin: int | None,
        tout: int | None,
        t0: float,
        ok: bool,
        error: str | None,
    ) -> int:
        ms = int((time.perf_counter() - t0) * 1000)
        self.calls.log(CallRecord(run_id, node, model, is_backup, tin, tout, ms, ok, error))
        return ms

    async def structured[T: BaseModel](
        self,
        node: Node,
        messages: list[dict[str, str]],
        schema: type[T],
        *,
        run_id: str | None = None,
        model: str | None = None,
        mode: Mode | None = None,
    ) -> Result[T]:
        mode = mode or self.s.nim_structured_mode
        primary = model or self.model_for(node)
        models = [(primary, False)]
        if self.s.model_backup and self.s.model_backup != primary and model is None:
            models.append((self.s.model_backup, True))

        last: LlmError | None = None
        spent = 0
        for m, is_backup in models:
            try:
                res = await self._one(node, m, is_backup, messages, schema, mode, run_id)
                res.failed_tokens += spent
                return res
            except LlmError as e:
                spent += e.tokens
                e.tokens = spent
                last = e
                # Only availability problems move to the backup. A schema failure would fail there too
                # for the same prompt, and we would rather see it.
                if e.kind not in ("http_status", "timeout", "transport", "truncated") or (
                    e.status is not None and e.status not in RETRY_STATUS
                ):
                    raise
                log.warning("llm primary failed, trying backup", extra={"kind": e.kind, "model": m})
        assert last is not None
        raise last

    async def _one[T: BaseModel](
        self,
        node: str,
        model: str,
        is_backup: bool,
        messages: list[dict[str, str]],
        schema: type[T],
        mode: Mode,
        run_id: str | None,
    ) -> Result[T]:
        content, tin, tout, ms = await self._post(
            node, model, self._body(model, messages, schema, mode), run_id, is_backup
        )
        try:
            return Result(schema.model_validate(extract_json(content)), model, is_backup, tin, tout, ms, False)
        except (ValueError, ValidationError) as first:
            err = str(first)[:800]
        repair = [
            *messages,
            {"role": "assistant", "content": content[:4000]},
            {
                "role": "user",
                "content": "That reply did not match the required JSON schema. Error:\n"
                + err
                + "\nReply again with only the corrected JSON object.",
            },
        ]
        try:
            content2, tin2, tout2, ms2 = await self._post(
                node, model, self._body(model, repair, schema, mode), run_id, is_backup
            )
        except LlmError as e:
            e.tokens += tin + tout
            raise
        try:
            value = schema.model_validate(extract_json(content2))
        except (ValueError, ValidationError) as e:
            err2 = LlmError("schema", model, msg=str(e)[:300])
            err2.tokens = tin + tout + tin2 + tout2
            raise err2 from e
        return Result(value, model, is_backup, tin + tin2, tout + tout2, ms + ms2, True)
