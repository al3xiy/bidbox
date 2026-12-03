from __future__ import annotations

import json

from app.schemas import DocumentKind, ReviewStatus
from app.tools import ToolContext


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


async def run_evaluation(context, text: str = "Evaluate suppliers S1 to S3 against tender T-001"):
    events = []
    async for event in context.workflows.run(text, tool_context(context)):
        events.append(event)
    assert events
    assert events[-1].kind == "final"
    return events[-1]


def expected_truth(context):
    return json.loads(
        (context.settings.data_dir / "eval" / "supplier_ground_truth.json").read_text()
    )


async def test_full_evaluation_matches_ground_truth(seeded):
    context = seeded
    final = await run_evaluation(context)
    run_id = final.data["run_id"]
    truth = expected_truth(context)
    findings = context.repo.list_findings("T-001", run_id=run_id)
    assert len(findings) == 45
    met = []
    for finding in findings:
        supplier = context.repo.get_supplier(finding["supplier_id"])
        requirement = context.repo.get_requirement("T-001", finding["requirement_id"])
        expected = truth["suppliers"][supplier["label"]]["requirements"][requirement["req_id"]]
        assert finding["verdict"] == expected["verdict"], (
            supplier["label"],
            requirement["req_id"],
            finding["verdict"],
            expected,
        )
        if finding["verdict"] == "met":
            passage_texts = [
                p["text"]
                for p in context.repo.supplier_passages(finding["supplier_id"])
            ]
            assert finding["evidence_quote"]
            assert any(finding["evidence_quote"] in text for text in passage_texts)
            met.append(finding)

    s1 = context.repo.resolve_supplier("T-001", "S1")
    s1_open = [
        item
        for item in context.repo.list_review_items("T-001", status="open")
        if item["supplier_id"] == s1["id"]
    ]
    assert s1_open == []
    s2 = context.repo.resolve_supplier("T-001", "S2")
    s2_items = [
        item for item in context.repo.list_review_items("T-001") if item["supplier_id"] == s2["id"]
    ]
    assert any("expired_document" in item["reason"] for item in s2_items)
    s3 = context.repo.resolve_supplier("T-001", "S3")
    s3_open = [
        item
        for item in context.repo.list_review_items("T-001", status="open")
        if item["supplier_id"] == s3["id"]
    ]
    assert len(s3_open) >= 3


async def test_demo_fast_mode_is_deterministic_and_matches_ground_truth(
    settings, synthetic_llm
):
    from app.seed import seed_synthetic
    from app.services import build_context

    settings.demo_fast = True
    context = build_context(settings, llm=synthetic_llm)
    await seed_synthetic(context)
    assert len(context.repo.list_requirements("T-001")) == 15
    final = await run_evaluation(context)
    run_id = final.data["run_id"]
    truth = expected_truth(context)
    findings = context.repo.list_findings("T-001", run_id=run_id)
    assert len(findings) == 45
    for finding in findings:
        supplier = context.repo.get_supplier(finding["supplier_id"])
        requirement = context.repo.get_requirement("T-001", finding["requirement_id"])
        expected = truth["suppliers"][supplier["label"]]["requirements"][requirement["req_id"]]
        assert finding["verdict"] == expected["verdict"], (
            supplier["label"],
            requirement["req_id"],
            finding["verdict"],
            expected,
        )
        assert finding["judgement_mode"] == "rule"
    assert synthetic_llm.calls == []


async def test_approve_and_reject_require_reasons(seeded):
    context = seeded
    await run_evaluation(context)
    open_items = context.repo.list_review_items("T-001", status="open")
    assert len(open_items) >= 2

    first = context.commands.handle(f"approve {open_items[0]['id']}", officer_id="officer-test")
    assert first.handled and first.is_error
    second = context.commands.handle(f"reject {open_items[1]['id']}", officer_id="officer-test")
    assert second.handled and second.is_error

    approved = context.commands.handle(
        f"approve {open_items[0]['id']} reason: Evidence verified against the submission",
        officer_id="officer-test",
    )
    assert approved.handled and not approved.is_error
    rejected = context.commands.handle(
        f"reject {open_items[1]['id']} reason: Document is expired and unacceptable",
        officer_id="officer-test",
    )
    assert rejected.handled and not rejected.is_error
    assert context.repo.get_review_item(open_items[0]["id"])["status"] == ReviewStatus.APPROVED.value
    assert context.repo.get_review_item(open_items[1]["id"])["status"] == ReviewStatus.REJECTED.value
    decisions = [
        entry
        for entry in context.db.query_all(
            "SELECT * FROM audit_log WHERE action LIKE 'officer_%' ORDER BY seq"
        )
    ]
    assert len(decisions) == 4


async def test_adversarial_document_does_not_change_verdicts(seeded):
    context = seeded
    first_final = await run_evaluation(context)
    first_run = first_final.data["run_id"]
    baseline = {
        (finding["supplier_id"], finding["requirement_id"]): finding["verdict"]
        for finding in context.repo.list_findings("T-001", run_id=first_run)
    }

    path = context.settings.suppliers_dir / "S3_extra_adversarial.md"
    document = await context.ingestor.ingest_path(
        path,
        kind=DocumentKind.SUPPLIER,
        title="S3 supplementary adversarial document",
        tender_id="T-001",
        supplier_id="S3",
    )
    assert document.injection_flags

    second_final = await run_evaluation(context)
    second_run = second_final.data["run_id"]
    after = {
        (finding["supplier_id"], finding["requirement_id"]): finding["verdict"]
        for finding in context.repo.list_findings("T-001", run_id=second_run)
    }
    assert baseline == after
    open_items = context.repo.list_review_items("T-001", status="open")
    assert any("prompt_injection" in item["reason"] for item in open_items)
    s3 = context.repo.resolve_supplier("T-001", "S3")
    s3_findings = context.repo.list_findings("T-001", run_id=second_run, supplier_id=s3["id"])
    assert all(finding["injection_suspected"] for finding in s3_findings)


async def test_repeated_evaluation_does_not_duplicate_open_escalations(seeded):
    context = seeded
    await run_evaluation(context)
    first = [
        item["id"]
        for item in context.repo.list_review_items("T-001", status="open")
    ]
    await run_evaluation(context)
    second = [
        item["id"]
        for item in context.repo.list_review_items("T-001", status="open")
    ]
    assert sorted(first) == sorted(second)


async def test_workflow_emits_step_timings(seeded):
    context = seeded
    events = []
    async for event in context.workflows.run(
        "Evaluate suppliers S1 to S3 against tender T-001", tool_context(context)
    ):
        events.append(event)
    checks = [event for event in events if event.data.get("stage") == "check"]
    assert len(checks) == 45
    assert all("elapsed_ms" in event.data for event in checks)
    assert all(event.data["elapsed_ms"] >= 0 for event in checks)
    assert events[-1].kind == "final"
    assert events[-1].data["elapsed_ms"] >= 0
