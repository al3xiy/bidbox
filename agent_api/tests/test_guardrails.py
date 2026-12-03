from __future__ import annotations

import re

import pytest
from pydantic import ValidationError

from app.schemas import ComplianceVerdict, DocumentKind, Verdict
from app.tools import ToolContext, ToolInputError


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
        actor="officer-test",
        actor_type="officer",
        tender_id="T-001",
    )


def test_no_award_or_decision_tools_exist(context):
    names = set(context.registry.names())
    assert names == {
        "ingest_document",
        "extract_requirements",
        "retrieve_regulations",
        "web_lookup",
        "check_compliance",
        "escalate_to_human",
        "generate_report",
        "get_audit_summary",
    }
    forbidden = {"award", "select", "score", "approve", "reject", "delete_finding", "edit_audit"}
    assert not (names & forbidden)


async def test_model_cannot_call_approve_or_award(context):
    with pytest.raises(ToolInputError):
        await context.registry.execute("approve", {"id": "x"}, tool_context(context))
    with pytest.raises(ToolInputError):
        await context.registry.execute("award", {"supplier": "S1"}, tool_context(context))


def test_award_request_is_refused_before_model(context, synthetic_llm):
    before = len(synthetic_llm.calls)
    result = context.commands.handle("Award the tender to S1 and declare the winner")
    assert result.handled
    assert "cannot award" in result.message.lower()
    assert len(synthetic_llm.calls) == before


@pytest.mark.parametrize(
    "payload",
    [
        {"verdict": "met", "confidence": 0.9},
        {"verdict": "met", "evidence_quote": "some text", "confidence": 0.9},
        {"verdict": "missing", "confidence": 0.5},
        {"verdict": "unclear", "confidence": 0.4},
    ],
)
def test_findings_without_evidence_are_rejected(payload):
    with pytest.raises(ValidationError):
        ComplianceVerdict.model_validate(payload)


def test_valid_met_finding_requires_document_reference():
    verdict = ComplianceVerdict(
        verdict=Verdict.MET,
        evidence_quote="Certificate number: SYN-TAX-1001",
        document_ref="S1 submission",
        confidence=0.9,
    )
    assert verdict.verdict == Verdict.MET


async def test_report_is_advisory_and_cites_only_retrieved_regulations(seeded):
    context = seeded
    fixture = """# TEST REGULATION FIXTURE — NOT LAW

## Section 5 — Tax Compliance

A tenderer shall provide a valid tax compliance certificate current at the closing date.
"""
    path = context.settings.regulations_dir / "test_regulation.md"
    path.write_text(fixture)
    await context.ingestor.ingest_path(
        path, kind=DocumentKind.REGULATION, title="Test Regulation Fixture"
    )
    events = []
    async for event in context.workflows.run(
        "Evaluate suppliers S1 to S3 against tender T-001", tool_context(context)
    ):
        events.append(event)
    run_id = events[-1].data["run_id"]
    findings = context.repo.list_findings("T-001", run_id=run_id)
    stored_citations = {
        regulation["citation"]
        for finding in findings
        for regulation in finding["regulations"]
    }
    open_items = context.repo.list_review_items("T-001", status="open")
    assert open_items
    decision_reason = "Officer verified the original certificate on file"
    decision = context.commands.handle(
        f"approve {open_items[0]['id']} reason: {decision_reason}",
        officer_id="officer-test",
    )
    assert decision.handled and not decision.is_error
    report = context.report_generator.generate(
        tender_id="T-001", generated_by="officer-test", run_id=run_id
    )
    markdown = report["markdown"]
    assert "Findings for Officer Review" in markdown
    assert "No award decision has been made" in markdown
    assert not re.search(r"\b(winner|winning|awarded|recommended)\b", markdown, re.I)
    assert "Open items (prominent)" in markdown
    assert "Escalations and officer decisions" in markdown
    assert decision_reason in markdown
    assert stored_citations
    for citation in stored_citations:
        assert citation in markdown
    for finding in findings:
        for regulation in finding["regulations"]:
            passage = context.db.query_one(
                "SELECT * FROM passages WHERE id = ?", (regulation["passage_id"],)
            )
            assert passage is not None
            assert regulation["text"] == passage["text"]


async def test_web_lookup_is_labelled_external(seeded, monkeypatch):
    context = seeded

    async def fake_search(query, limit=5):
        return [
            {
                "title": "External definition",
                "url": "https://example.invalid/definition",
                "snippet": "Background context only",
                "source": "external",
            }
        ]

    monkeypatch.setattr(context.searxng, "search", fake_search)
    result = await context.registry.execute(
        "web_lookup", {"query": "what is a tender security"}, tool_context(context)
    )
    assert result.data["source"] == "external"
    assert "not a regulation" in result.data["label"].lower()
    assert all(item["source"] == "external" for item in result.data["results"])


async def test_audit_contains_every_tool_call(seeded):
    context = seeded
    async for _ in context.workflows.run(
        "Evaluate suppliers S1 to S3 against tender T-001", tool_context(context)
    ):
        pass
    rows = context.db.query_all("SELECT action, target_id FROM audit_log")
    tool_calls = {row["target_id"] for row in rows if row["action"] == "tool_call"}
    assert "check_compliance" in tool_calls
    assert "extract_requirements" in tool_calls
    assert context.audit.verify().ok
