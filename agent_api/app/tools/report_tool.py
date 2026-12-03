from __future__ import annotations

import json

from ..schemas.tools import GenerateReportInput
from .base import Tool, ToolContext, ToolResult


async def generate_report(payload: GenerateReportInput, context: ToolContext) -> ToolResult:
    report = context.report_generator.generate(
        tender_id=payload.tender_id,
        generated_by=context.actor,
        run_id=context.run_id,
    )
    data = {
        "report_id": report["report_id"],
        "tender_id": report["tender_id"],
        "sha256": report["sha256"],
        "file_path": report["file_path"],
        "open_items": report["open_items"],
        "markdown": report["markdown"],
    }
    return ToolResult(content=json.dumps(data, indent=2), data=data)


TOOL = Tool(
    name="generate_report",
    description=(
        "Compile the evidence-backed evaluation report from stored findings. The report is "
        "advisory, includes officer decisions and flags all open escalations. It never "
        "awards or recommends a single supplier."
    ),
    input_model=GenerateReportInput,
    handler=generate_report,
)
