"""FastAPI app: HTML pages (Jinja + htmx) and JSON endpoints."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from scout import db
from scout.config import get_settings
from scout.guardrails import events
from scout.logging import setup_logging
from scout.timeutil import display, utcnow
from scout.web import debug

HERE = Path(__file__).resolve().parent

setup_logging()
app = FastAPI(title="Exposure Scout", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")
app.include_router(debug.router)

if get_settings().database_url_log is not None:
    events.set_default_sink(events.DbSink())


# Not /healthz: Cloud Run's front end reserves some paths ending in "z" and answers 404 itself.
@app.get("/health")
def health() -> dict[str, Any]:
    # Cheap on purpose: no DB, no network. Cloud Run probes hit this.
    return {"status": "ok", "sha": get_settings().git_sha}


@app.get("/ready")
def ready() -> JSONResponse:
    # Not a Cloud Run probe. Proves the deployed service reaches Neon with the read-only role.
    try:
        with db.connect("ro") as conn:
            row = conn.execute("SELECT value FROM app_meta WHERE key = 'schema'").fetchone()
        return JSONResponse({"db": "ok", "schema": row[0] if row else None})
    except Exception as e:  # noqa: BLE001 - report the class only, never the DSN
        return JSONResponse({"db": "error", "error": type(e).__name__}, status_code=503)


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    s = get_settings()
    return templates.TemplateResponse(
        request,
        "index.html",
        {"now": display(utcnow(), s.display_tz), "sha": s.git_sha},
    )
