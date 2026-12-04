"""FastAPI app: HTML pages (Jinja + htmx) and JSON endpoints."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from scout.config import get_settings
from scout.logging import setup_logging
from scout.timeutil import display, utcnow

HERE = Path(__file__).resolve().parent

setup_logging()
app = FastAPI(title="Exposure Scout", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")


# Not /healthz: Cloud Run's front end reserves some paths ending in "z" and answers 404 itself.
@app.get("/health")
def healthz() -> dict[str, Any]:
    # Cheap on purpose: no DB, no network. Cloud Run probes hit this.
    return {"status": "ok", "sha": get_settings().git_sha}


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    s = get_settings()
    return templates.TemplateResponse(
        request,
        "index.html",
        {"now": display(utcnow(), s.display_tz), "sha": s.git_sha},
    )
