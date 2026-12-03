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

    batch_size = max(1, context.settings.extraction_batch_chunks)
    batches = [passages[index : index + batch_size] for index in range(0, len(passages), batch_size)]
    drafts = []
    for batch_index, batch in enumerate(batches, start=1):
        messages = [
            {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": extraction_user_prompt(
                    payload.tender_id,
                    batch,
                    batch_index=batch_index,
                    batch_total=len(batches),
                ),
            },
        ]
        last_error = ""
        parsed_batch = None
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
                input_summary={
                    "prompt": "extract_requirements",
                    "batch": f"{batch_index}/{len(batches)}",
                    "attempt": attempt + 1,
                },
                output_summary={"model": result.model, "content": result.content},
                model=result.model or context.settings.chat_model,
                prompt_version=context.settings.prompt_version,
            )
            try:
                data = extract_json(result.content)
                parsed_batch = RequirementExtraction.model_validate(data)
                break
            except Exception as exc:
                last_error = str(exc)
                messages = messages + [
                    {
                        "role": "user",
                        "content": (
                            "Your previous answer was rejected by schema validation: "
                            f"{last_error}. Return only a valid JSON object matching the "
                            "required shape. Do not add commentary."
                        ),
                    }
                ]
        if parsed_batch is None:
            item_id, _ = context.repo.create_review_item(
                tender_id=payload.tender_id,
                reason=EscalationReason.INVALID_MODEL_OUTPUT.value,
                explanation=(
                    f"Requirement extraction failed validation for batch "
                    f"{batch_index}/{len(batches)} after retries: {last_error}"
                ),
                evidence=last_error,
            )
            return ToolResult(
                content=json.dumps(
                    {
                        "error": "requirement extraction failed validation",
                        "batch": batch_index,
                        "detail": last_error,
                        "review_item": item_id,
                    },
                    indent=2,
                ),
                data={"error": last_error, "review_item": item_id},
                is_error=True,
            )
        drafts.extend(parsed_batch.requirements)

    seen = set()
    merged = []
    for draft in drafts:
        key = " ".join(draft.text.strip().lower().split())
        if key in seen:
            continue
        seen.add(key)
        merged.append(draft)
    if not merged:
        item_id, _ = context.repo.create_review_item(
            tender_id=payload.tender_id,
            reason=EscalationReason.INVALID_MODEL_OUTPUT.value,
            explanation="Requirement extraction returned no usable requirements.",
            evidence="",
        )
        return ToolResult(
            content=json.dumps(
                {
                    "error": "requirement extraction returned no requirements",
                    "review_item": item_id,
                },
                indent=2,
            ),
            data={"error": "no requirements", "review_item": item_id},
            is_error=True,
        )

    used_ids = set()
    next_number = 1
    normalised = []
    for draft in merged:
        req_id = draft.req_id
        if req_id in used_ids:
            while f"R{next_number}" in used_ids:
                next_number += 1
            req_id = f"R{next_number}"
        used_ids.add(req_id)
        normalised.append(
            draft if req_id == draft.req_id else draft.model_copy(update={"req_id": req_id})
        )

    extraction = RequirementExtraction(
        tender_id=payload.tender_id,
        requirements=normalised,
        notes=f"Extracted from {len(batches)} tender batches.",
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
