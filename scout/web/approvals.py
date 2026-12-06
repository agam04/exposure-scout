"""F4 approval endpoint (G4). The only way a paused run continues. Admin token required; the decision is
validated here and again inside the graph."""

from __future__ import annotations

import hashlib
import json
import uuid
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response

from scout import db
from scout.agent import runner
from scout.web import queries
from scout.web.auth import COOKIE, require_admin

router = APIRouter()


# CAPMAP:G4:start
@router.post("/runs/{run_id}/approval", dependencies=[Depends(require_admin)])
async def approve(request: Request, run_id: str) -> Response:
    try:
        uuid.UUID(run_id)
    except ValueError as e:
        raise HTTPException(404) from e
    body = await request.body()
    if len(body) > 16_384:
        raise HTTPException(413, "form too large")
    form = parse_qs(body.decode("utf-8", errors="replace"), max_num_fields=300)
    decision = (form.get("decision") or [""])[0]
    gate = (form.get("gate") or [""])[0]
    if decision not in ("approve", "reject"):
        raise HTTPException(400, "decision must be approve or reject")
    run = queries.run(run_id)
    if run is None:
        raise HTTPException(404)
    if run["status"] != "awaiting_approval" or run.get("pending_gate") != gate:
        raise HTTPException(409, "this run is not waiting for that decision")
    exclude = [x for x in form.get("exclude", []) if _is_uuid(x)]
    actor = "admin-ui" if request.cookies.get(COOKIE) else "admin-api"
    client = request.client.host if request.client else ""
    with db.connect("writer") as conn:
        conn.execute(
            "INSERT INTO approvals (run_id, gate, decision, excluded, actor, client_hash)"
            " VALUES (%s, %s, %s, %s::jsonb, %s, %s)",
            (run_id, gate, decision, json.dumps(exclude), actor, hashlib.sha256(client.encode()).hexdigest()[:16]),
        )
    runner.start_resume(run_id, {"decision": decision, "exclude": exclude, "actor": actor})
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


# CAPMAP:G4:end


def _is_uuid(x: str) -> bool:
    try:
        uuid.UUID(x)
        return True
    except ValueError:
        return False
