"""Memory page, corrections and watchlist (F3, G7), admin login."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from scout.agent import runner
from scout.edgar.client import SecError
from scout.edgar.companies import company_index
from scout.guardrails.input import validate_company
from scout.memory import store
from scout.web import queries
from scout.web.auth import COOKIE, is_admin, require_admin, token_ok
from scout.web.runs import read_form
from scout.web.templating import templates

router = APIRouter()


@router.get("/admin", response_class=HTMLResponse)
def admin_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "admin.html", {"admin": is_admin(request), "error": None})


@router.post("/admin")
async def admin_login(request: Request) -> Response:
    data = await read_form(request)
    if not token_ok(data.get("token")):
        from scout.guardrails import events

        events.record("G4", "admin_denied", raw_input=data.get("token", ""), path="/admin")
        return templates.TemplateResponse(
            request, "admin.html", {"admin": False, "error": "Wrong token."}, status_code=401
        )
    resp = RedirectResponse(data.get("next") or "/", status_code=303)
    resp.set_cookie(
        COOKIE,
        data["token"],
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https",
        max_age=8 * 3600,
    )
    return resp


@router.post("/admin/logout")
def admin_logout() -> Response:
    resp = RedirectResponse("/", status_code=303)
    resp.delete_cookie(COOKIE)
    return resp


@router.post("/findings/{finding_id}/correction", dependencies=[Depends(require_admin)])
async def correct(request: Request, finding_id: str) -> Response:
    data = await read_form(request)
    try:
        store.save_correction(finding_id, data.get("verdict", ""), data.get("note", ""))
    except store.CorrectionError as e:
        raise HTTPException(400, str(e)) from e
    back = data.get("back", "")
    try:
        uuid.UUID(back)
        return RedirectResponse(f"/runs/{back}#report", status_code=303)
    except ValueError:
        return RedirectResponse("/memory", status_code=303)


@router.post("/watchlist", dependencies=[Depends(require_admin)])
async def watch(request: Request) -> Response:
    data = await read_form(request)
    company = data.get("company", "")
    if validate_company(company):
        raise HTTPException(400, "enter a company name or ticker")
    try:
        idx = await company_index(runner.sec())
    except SecError as e:
        raise HTTPException(503, "SEC company list unavailable") from e
    c = idx.resolve(company)
    if c is None:
        raise HTTPException(400, f"could not match {company!r} to one SEC registrant")
    try:
        store.add_watch(c.cik, c.title, data.get("note", ""))
    except store.CorrectionError as e:
        raise HTTPException(400, str(e)) from e
    return RedirectResponse("/memory", status_code=303)


@router.post("/watchlist/{cik}/remove", dependencies=[Depends(require_admin)])
def unwatch(cik: str) -> Response:
    if not cik.isdigit() or len(cik) > 10:
        raise HTTPException(400, "bad cik")
    store.remove_watch(cik.zfill(10))
    return RedirectResponse("/memory", status_code=303)


@router.get("/memory", response_class=HTMLResponse)
def memory_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "memory.html",
        {
            "admin": is_admin(request),
            "watchlist": queries.watchlist(),
            "corrections": queries.corrections(),
            "reports": queries.recent_reports(),
        },
    )
