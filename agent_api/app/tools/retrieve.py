from __future__ import annotations

import json

from ..schemas.tools import RetrieveRegulationsInput
from .base import Tool, ToolContext, ToolResult


async def retrieve_regulations(
    payload: RetrieveRegulationsInput, context: ToolContext
) -> ToolResult:
    passages = await context.retriever.search(
        payload.query, collection="regulations", top_k=payload.top_k
    )
    data = {
        "query": payload.query,
        "passages": [passage.model_dump(mode="json") for passage in passages],
        "note": (
            "Citations come only from the ingested regulation corpus. No passage was found."
            if not passages
            else "Regulation passages retrieved from the local corpus."
        ),
    }
    return ToolResult(content=json.dumps(data, indent=2), data=data)


TOOL = Tool(
    name="retrieve_regulations",
    description=(
        "Hybrid retrieval over the ingested regulation corpus. Returns passages with "
        "citation metadata only. Never invents regulation text."
    ),
    input_model=RetrieveRegulationsInput,
    handler=retrieve_regulations,
)
