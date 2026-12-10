"""FastAPI app: HTML pages (Jinja + htmx) and JSON endpoints."""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from scout import db
from scout.config import get_settings
from scout.guardrails import events
from scout.logging import setup_logging
from scout.web import approvals, debug, memory, runs

HERE = Path(__file__).resolve().parent

setup_logging()
log = logging.getLogger("scout.app")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    if get_settings().database_url_writer is not None:
        try:
            from scout.agent.runner import mark_stale_runs

            n = mark_stale_runs()
            if n:
                log.warning("marked stale runs failed", extra={"count": n})
        except Exception as e:  # noqa: BLE001 - startup must not fail on this
            log.error("stale run check failed: %s", type(e).__name__)
    yield


app = FastAPI(title="Exposure Scout", docs_url=None, redoc_url=None, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
app.include_router(debug.router)
app.include_router(runs.router)
app.include_router(memory.router)
app.include_router(approvals.router)

if get_settings().database_url_log is not None:
    events.set_default_sink(events.DbSink())


# Not /healthz: Cloud Run's front end reserves some paths ending in "z" and answers 404 itself.
@app.get("/health")
def health() -> dict[str, Any]:
    # Cheap on purpose: no DB, no network. Cloud Run probes hit this.
    return {"status": "ok", "sha": get_settings().git_sha, "revision": os.environ.get("K_REVISION", "local")}


@app.get("/ready")
def ready() -> JSONResponse:
    # Not a Cloud Run probe. Proves the deployed service reaches Neon with the read-only role.
    try:
        with db.connect("ro") as conn:
            row = conn.execute("SELECT value FROM app_meta WHERE key = 'schema'").fetchone()
        return JSONResponse({"db": "ok", "schema": row[0] if row else None})
    except Exception as e:  # noqa: BLE001 - report the class only, never the DSN
        return JSONResponse({"db": "error", "error": type(e).__name__}, status_code=503)
