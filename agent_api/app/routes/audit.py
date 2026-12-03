from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from .deps import require_api_key

router = APIRouter(prefix="/audit", dependencies=[Depends(require_api_key)])


@router.get("")
async def audit_entries(
    request: Request,
    tender_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
):
    context = request.app.state.context
    if tender_id:
        rows = context.db.query_all(
            """SELECT * FROM audit_log
               WHERE target_id = ? OR input_summary LIKE ? OR output_summary LIKE ?
               ORDER BY seq DESC LIMIT ?""",
            (tender_id, f"%{tender_id}%", f"%{tender_id}%", limit),
        )
    else:
        rows = context.db.query_all(
            "SELECT * FROM audit_log ORDER BY seq DESC LIMIT ?", (limit,)
        )
    return {"entries": [dict(row) for row in rows]}


@router.get("/verify")
async def audit_verify(request: Request):
    verification = request.app.state.context.audit.verify()
    return verification.__dict__
