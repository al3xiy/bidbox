from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from .deps import require_api_key

router = APIRouter(prefix="/reports", dependencies=[Depends(require_api_key)])


@router.get("")
async def list_reports(
    request: Request, tender_id: str | None = Query(default=None)
):
    context = request.app.state.context
    return {"reports": context.repo.list_reports(tender_id)}


@router.get("/{report_id}")
async def get_report(request: Request, report_id: str):
    report = request.app.state.context.repo.get_report(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="report not found")
    return report


@router.get("/{report_id}/download", response_class=PlainTextResponse)
async def download_report(request: Request, report_id: str):
    report = request.app.state.context.repo.get_report(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="report not found")
    return PlainTextResponse(
        report["markdown"],
        media_type="text/markdown",
        headers={
            "Content-Disposition": f'attachment; filename="evaluation-{report_id}.md"'
        },
    )
