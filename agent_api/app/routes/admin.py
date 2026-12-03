from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from ..seed import seed_synthetic
from ..tools import ToolContext
from .deps import require_api_key

router = APIRouter(prefix="/admin", dependencies=[Depends(require_api_key)])


@router.post("/seed")
async def seed(request: Request, include_adversarial: bool = False):
    context = request.app.state.context
    try:
        result = await seed_synthetic(
            context, include_adversarial=include_adversarial
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result


@router.post("/extract/{tender_id}")
async def extract(request: Request, tender_id: str):
    context = request.app.state.context
    tool_context = ToolContext(
        settings=context.settings,
        db=context.db,
        repo=context.repo,
        audit=context.audit,
        ingestor=context.ingestor,
        retriever=context.retriever,
        checker=context.checker,
        report_generator=context.report_generator,
        searxng_client=context.searxng,
        llm=context.llm,
        actor="admin",
        tender_id=tender_id,
    )
    result = await context.registry.execute(
        "extract_requirements", {"tender_id": tender_id}, tool_context
    )
    return result.data
