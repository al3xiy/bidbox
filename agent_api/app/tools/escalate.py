from __future__ import annotations

import json

from ..schemas.tools import EscalateToHumanInput
from .base import Tool, ToolContext, ToolResult


async def escalate_to_human(
    payload: EscalateToHumanInput, context: ToolContext
) -> ToolResult:
    if context.repo.get_tender(payload.tender_id) is None:
        raise ValueError(f"unknown tender {payload.tender_id}")
    if payload.supplier_id:
        supplier = context.repo.resolve_supplier(payload.tender_id, payload.supplier_id)
        if supplier is None:
            raise ValueError(f"unknown supplier {payload.supplier_id}")
        payload.supplier_id = supplier["id"]
    if payload.requirement_id:
        requirement = context.repo.get_requirement(
            payload.tender_id, payload.requirement_id
        )
        if requirement is None:
            raise ValueError(f"unknown requirement {payload.requirement_id}")
        payload.requirement_id = requirement["id"]
    if payload.finding_id and context.repo.get_finding(payload.finding_id) is None:
        raise ValueError(f"unknown finding {payload.finding_id}")

    item_id, created = context.repo.create_review_item(
        tender_id=payload.tender_id,
        supplier_id=payload.supplier_id,
        requirement_id=payload.requirement_id,
        finding_id=payload.finding_id,
        reason=payload.reason.value,
        explanation=payload.explanation,
        evidence=payload.evidence,
        regulation_refs=payload.regulation_refs,
    )
    item = context.repo.get_review_item(item_id)
    data = {"review_item": item, "created": created}
    return ToolResult(content=json.dumps(data, indent=2, default=str), data=data)


TOOL = Tool(
    name="escalate_to_human",
    description=(
        "Create a review queue item for a human procurement officer. Use for ambiguous, "
        "conflicting, expired or low-confidence findings, or when model output failed "
        "validation."
    ),
    input_model=EscalateToHumanInput,
    handler=escalate_to_human,
)
