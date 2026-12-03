from __future__ import annotations

import json

from ..schemas.tools import CheckComplianceInput
from .base import Tool, ToolContext, ToolResult


def _run_id_for(context: ToolContext, tender_id: str) -> str:
    if context.run_id:
        return context.run_id
    row = context.db.query_one(
        "SELECT id FROM runs WHERE tender_id = ? AND status = 'running' ORDER BY started_at DESC LIMIT 1",
        (tender_id,),
    )
    if row:
        context.run_id = row["id"]
        return row["id"]
    context.run_id = context.repo.create_run(tender_id)
    return context.run_id


async def check_compliance(payload: CheckComplianceInput, context: ToolContext) -> ToolResult:
    tender = context.repo.get_tender(payload.tender_id)
    if tender is None:
        raise ValueError(f"unknown tender {payload.tender_id}")
    supplier = context.repo.resolve_supplier(payload.tender_id, payload.supplier_id)
    if supplier is None:
        raise ValueError(f"unknown supplier {payload.supplier_id}")
    requirement = context.repo.get_requirement(payload.tender_id, payload.requirement_id)
    if requirement is None:
        raise ValueError(f"unknown requirement {payload.requirement_id}")
    run_id = _run_id_for(context, payload.tender_id)
    finding = await context.checker.check(
        tender_id=payload.tender_id,
        supplier=supplier,
        requirement=requirement,
        run_id=run_id,
        actor=context.actor,
    )
    data = {
        "tender_id": payload.tender_id,
        "supplier": supplier["label"],
        "requirement": requirement["req_id"],
        "run_id": run_id,
        "finding": finding,
    }
    return ToolResult(content=json.dumps(data, indent=2, default=str), data=data)


TOOL = Tool(
    name="check_compliance",
    description=(
        "Check one supplier against one requirement. Produces a met/missing/unclear verdict "
        "with verbatim evidence where met, a confidence score, and any required escalation. "
        "This is a finding for human review, not an award decision."
    ),
    input_model=CheckComplianceInput,
    handler=check_compliance,
)
