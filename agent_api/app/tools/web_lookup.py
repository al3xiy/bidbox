from __future__ import annotations

import json

from ..schemas.tools import WebLookupInput
from .base import Tool, ToolContext, ToolResult


async def web_lookup(payload: WebLookupInput, context: ToolContext) -> ToolResult:
    try:
        results = await context.searxng_client.search(payload.query)
        error = None
    except Exception as exc:
        results = []
        error = str(exc)
    data = {
        "query": payload.query,
        "results": results,
        "source": "external",
        "label": "EXTERNAL CONTEXT — not a regulation source and not a basis for a verdict",
        "error": error,
    }
    return ToolResult(
        content=json.dumps(data, indent=2),
        data=data,
        is_error=bool(error),
    )


TOOL = Tool(
    name="web_lookup",
    description=(
        "Restricted self-hosted web search for background context such as definitions. "
        "Results are external context only, never a regulation citation and never a basis "
        "for a compliance verdict."
    ),
    input_model=WebLookupInput,
    handler=web_lookup,
)
