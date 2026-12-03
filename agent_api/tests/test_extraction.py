from __future__ import annotations

import json

from app.config import Settings
from app.llm import ChatResult
from app.seed import seed_synthetic
from app.services import build_context
from app.tools import ToolContext
from tests.conftest import SyntheticLLM


def tool_context(context) -> ToolContext:
    return ToolContext(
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
        actor="test-agent",
        tender_id="T-001",
    )


async def test_requirement_extraction_matches_ground_truth(seeded):
    context = seeded
    result = await context.registry.execute(
        "extract_requirements", {"tender_id": "T-001"}, tool_context(context)
    )
    assert not result.is_error
    stored = {requirement["req_id"]: requirement for requirement in result.data["requirements"]}
    ground_truth = json.loads(
        (context.settings.data_dir / "eval" / "requirements_ground_truth.json").read_text()
    )["requirements"]
    assert len(stored) == len(ground_truth) == 15
    for expected in ground_truth:
        requirement = stored[expected["req_id"]]
        assert requirement["category"] == expected["category"]
        assert bool(requirement["mandatory"]) is expected["mandatory"]


class InvalidExtractionLLM(SyntheticLLM):
    async def chat(self, messages, **kwargs):
        self.calls.append({"messages": messages, **kwargs})
        prompt = "\n".join(str(message.get("content", "")) for message in messages)
        if "Extract every requirement" in prompt:
            return ChatResult(content="this is not json at all", model="invalid-test-llm")
        return await super().chat(messages, **kwargs)


async def test_invalid_extraction_is_retried_then_escalated(settings: Settings):
    llm = InvalidExtractionLLM(settings.data_dir / "eval" / "supplier_ground_truth.json")
    context = build_context(settings, llm=llm)
    await seed_synthetic(context)
    result = await context.registry.execute(
        "extract_requirements", {"tender_id": "T-001"}, tool_context(context)
    )
    assert result.is_error
    extraction_calls = [
        call
        for call in llm.calls
        if "Extract every requirement" in str(call["messages"][-1].get("content"))
        or any("Extract every requirement" in str(m.get("content")) for m in call["messages"])
    ]
    assert len(extraction_calls) == settings.extraction_retries + 1
    open_items = context.repo.list_review_items(tender_id="T-001", status="open")
    assert any("invalid_model_output" in item["reason"] for item in open_items)
