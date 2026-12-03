from __future__ import annotations

import json

from ..schemas.tools import AuditSummaryInput
from .base import Tool, ToolContext, ToolResult


async def get_audit_summary(
    payload: AuditSummaryInput, context: ToolContext
) -> ToolResult:
    if payload.tender_id:
        rows = context.db.query_all(
            """SELECT * FROM audit_log
               WHERE target_id = ? OR input_summary LIKE ?
               ORDER BY seq DESC LIMIT ?""",
            (payload.tender_id, f"%{payload.tender_id}%", payload.limit),
        )
    else:
        rows = context.db.query_all(
            "SELECT * FROM audit_log ORDER BY seq DESC LIMIT ?", (payload.limit,)
        )
    verification = context.audit.verify()
    data = {
        "entries": [dict(row) for row in rows],
        "verification": {
            "ok": verification.ok,
            "checked": verification.checked,
            "first_broken_seq": verification.first_broken_seq,
            "message": verification.message,
        },
    }
    return ToolResult(content=json.dumps(data, indent=2, default=str), data=data)


TOOL = Tool(
    name="get_audit_summary",
    description=(
        "Read-only audit view for an officer's questions about what happened, including "
        "hash-chain verification status."
    ),
    input_model=AuditSummaryInput,
    handler=get_audit_summary,
)
