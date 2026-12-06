"""Run pages: start a run, watch it, read the evidence panels."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, timedelta
from typing import Any
from urllib.parse import parse_qs

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from scout.agent import runner
from scout.config import get_settings
from scout.edgar.client import SecError
from scout.edgar.companies import company_index
from scout.guardrails.budget import IpRateLimiter
from scout.guardrails.input import validate_company, validate_question
from scout.web import queries
from scout.web.auth import is_admin
from scout.web.templating import templates

router = APIRouter()
ACTIVE = {"queued", "running"}  # page polls while in these states
limiter = IpRateLimiter(get_settings().api_rate_limit_per_min)


def _index(
    request: Request,
    *,
    error: str | None = None,
    form: dict[str, str] | None = None,
    candidates: list[str] | None = None,
    status: int = 200,
) -> HTMLResponse:
    s = get_settings()
    try:
        runs = queries.recent_runs()
    except Exception:  # noqa: BLE001 - the form must render even if the DB is down
        runs = []
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "runs": runs,
            "error": error,
            "form": form or {},
            "candidates": candidates or [],
            "llm_ready": s.nim_api_key is not None and bool(s.model_extract),
        },
        status_code=status,
    )


@router.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    return _index(request)


async def read_form(request: Request, max_bytes: int = 4096) -> dict[str, str]:
    """URL-encoded form body without python-multipart. Size-capped (G6)."""
    body = await request.body()
    if len(body) > max_bytes:
        raise HTTPException(413, "form too large")
    parsed = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True, max_num_fields=10)
    return {k: v[0] for k, v in parsed.items()}


@router.post("/runs")
async def create(request: Request) -> Response:
    # G5: per-IP limit on run creation. uvicorn runs with proxy headers, so this is the real client IP.
    if not limiter.allow(request.client.host if request.client else "unknown"):
        return _index(request, error="Too many runs from your address. Wait a minute.", status=429)
    data = await read_form(request)
    company, question, mode = data.get("company", ""), data.get("question", ""), data.get("mode", "agent")
    form = {"company": company, "question": question}
    for rej in (validate_company(company), validate_question(question)):
        if rej:
            return _index(request, error=rej.message, form=form, status=400)
    try:
        idx = await company_index(runner.sec())
    except SecError:
        return _index(request, error="SEC company list is unavailable right now. Try again.", form=form, status=503)
    target = idx.resolve(company)
    if target is None:
        cands = [f"{c.title} ({c.ticker})" for c in idx.candidates(company)]
        return _index(
            request,
            error=f"Could not match '{company}' to one SEC registrant. Use a ticker or the exact name.",
            form=form,
            candidates=cands,
            status=400,
        )
    end = date.today()
    window = (end - timedelta(days=730), end)
    run_id = runner.start(question.strip(), target, window, "single_shot" if mode == "single_shot" else "agent")
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


def _ctx(run_id: str) -> dict[str, Any]:
    try:
        uuid.UUID(run_id)
    except ValueError as e:
        raise HTTPException(404) from e
    r = queries.run(run_id)
    if r is None:
        raise HTTPException(404)
    by_sq: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in queries.rounds(run_id):
        by_sq[row["sub_question_id"]].append(row)
    report, findings = queries.report(run_id)
    meta = r.get("plan") or {}
    return {
        "run": r,
        "active": r["status"] in ACTIVE,
        "rounds_by_sq": dict(by_sq),
        "report": report,
        "findings": findings,
        "plan": (meta.get("plan") or {}).get("sub_questions", []),
        "plan_source": meta.get("source"),
        "research": meta.get("research", []),
        "tokens": meta.get("tokens"),
        "events": queries.guardrail_events(run_id),
        "revisions": queries.plan_revisions(run_id),
        "approvals": queries.approvals(run_id),
        "memory": meta.get("memory") or {},
        "original_plan": (meta.get("original_plan") or {}).get("sub_questions", []),
    }


@router.get("/runs/{run_id}", response_class=HTMLResponse)
def run_page(request: Request, run_id: str) -> HTMLResponse:
    return templates.TemplateResponse(request, "run.html", {**_ctx(run_id), "admin": is_admin(request)})


@router.get("/runs/{run_id}/panels", response_class=HTMLResponse)
def run_panels(request: Request, run_id: str) -> HTMLResponse:
    return templates.TemplateResponse(request, "_panels.html", {**_ctx(run_id), "admin": is_admin(request)})


@router.get("/runs", response_class=HTMLResponse)
def runs_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "runs.html", {"runs": queries.recent_runs(100)})


@router.get("/guardrails", response_class=HTMLResponse)
def guardrails_page(request: Request) -> HTMLResponse:
    counts, recent = queries.guardrail_summary()
    return templates.TemplateResponse(request, "guardrails.html", {"counts": counts, "recent": recent})
