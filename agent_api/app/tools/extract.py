from __future__ import annotations

import json

from ..llm import extract_json
from ..prompts import EXTRACTION_SYSTEM_PROMPT, extraction_user_prompt
from ..schemas import EscalationReason, RequirementExtraction
from ..schemas.tools import ExtractRequirementsInput
from .base import Tool, ToolContext, ToolResult


async def extract_requirements(
    payload: ExtractRequirementsInput, context: ToolContext
) -> ToolResult:
    tender = context.repo.get_tender(payload.tender_id)
    if tender is None:
        raise ValueError(f"unknown tender {payload.tender_id}")
    document_id = tender.get("document_id")
    if not document_id:
        documents = context.repo.list_documents(tender_id=payload.tender_id)
        if not documents:
            raise ValueError(f"tender {payload.tender_id} has no ingested document")
        document_id = documents[0]["id"]
    passages = context.repo.passages_for_document(document_id)
    if not passages:
        raise ValueError(f"tender document {document_id} has no passages")

    messages = [
        {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": extraction_user_prompt(payload.tender_id, passages),
        },
    ]
    last_error = ""
    extraction: RequirementExtraction | None = None
    for attempt in range(context.settings.extraction_retries + 1):
        result = await context.llm.chat(
            messages,
            temperature=0.0,
            max_tokens=2200,
            response_format={"type": "json_object"},
        )
        context.audit.append(
            actor_type="agent",
            actor_id=context.actor,
            action="model_call",
            target_type="tender",
            target_id=payload.tender_id,
            input_summary={"prompt": "extract_requirements", "attempt": attempt + 1},
            output_summary={"model": result.model, "content": result.content},
            model=result.model or context.settings.chat_model,
            prompt_version=context.settings.prompt_version,
        )
        try:
            data = extract_json(result.content)
            extraction = RequirementExtraction.model_validate(data)
            break
        except Exception as exc:
            last_error = str(exc)
            messages = messages + [
                {
                    "role": "user",
                    "content": (
                        "Your previous answer was rejected by schema validation: "
                        f"{last_error}. Return only a valid JSON object matching the required "
                        "shape. Do not add commentary."
                    ),
                }
            ]

    if extraction is None:
        item_id, _ = context.repo.create_review_item(
            tender_id=payload.tender_id,
            reason=EscalationReason.INVALID_MODEL_OUTPUT.value,
            explanation=(
                "Requirement extraction failed schema validation after retries: " + last_error
            ),
            evidence=last_error,
        )
        return ToolResult(
            content=json.dumps(
                {
                    "error": "requirement extraction failed validation",
                    "detail": last_error,
                    "review_item": item_id,
                },
                indent=2,
            ),
            data={"error": last_error, "review_item": item_id},
            is_error=True,
        )

    stored = context.repo.save_requirements(payload.tender_id, extraction)
    return ToolResult(
        content=json.dumps(
            {"tender_id": payload.tender_id, "requirements": stored}, indent=2
        ),
        data={"tender_id": payload.tender_id, "requirements": stored},
    )


TOOL = Tool(
    name="extract_requirements",
    description=(
        "Extract structured requirements and eligibility criteria from an ingested tender. "
        "Output is schema-validated and retried before being escalated."
    ),
    input_model=ExtractRequirementsInput,
    handler=extract_requirements,
)
