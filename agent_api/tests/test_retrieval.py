from __future__ import annotations

from app.schemas import DocumentKind

FIXTURE = """# TEST REGULATION FIXTURE — NOT LAW

This file is a retrieval test fixture only. It is not a real regulation and must never
be used as a legal citation.

## Section 5 — Tax Compliance

A tenderer shall provide a valid tax compliance certificate. The certificate must be
current at the closing date and must be issued by the revenue authority.

## Section 6 — Tender Security

A tender security shall be valid for at least one hundred and twenty days from the
closing date and shall be issued by an approved financial institution.

## Section 7 — Reservation Schemes

At least thirty per cent of the contract value shall be reserved for enterprises owned
by youth, women or persons with disabilities, where applicable.
"""


async def test_hybrid_retrieval_returns_correct_section(settings, context):
    path = settings.regulations_dir / "test_fixture_regulation.md"
    path.write_text(FIXTURE)
    context.repo.create_tender("T-001", "Test tender")
    await context.ingestor.ingest_path(
        path, kind=DocumentKind.REGULATION, title="Test Regulation Fixture"
    )
    results = await context.retriever.search("valid tax compliance certificate", top_k=5)
    assert results
    assert any("Tax Compliance" in (passage.section or "") for passage in results)
    for passage in results:
        assert passage.citation
        assert passage.section
        assert passage.external is False

    dense = await context.retriever.search_dense_only(
        "tender security one hundred twenty days", top_k=5
    )
    assert any("Tender Security" in (passage.section or "") for passage in dense)


async def test_retrieval_never_returns_unrelated_fake_citation(settings, context):
    path = settings.regulations_dir / "test_fixture_regulation.md"
    path.write_text(FIXTURE)
    document = await context.ingestor.ingest_path(
        path, kind=DocumentKind.REGULATION, title="Test Regulation Fixture"
    )
    results = await context.retriever.search("reservation youth women disabilities", top_k=3)
    assert results
    assert all(
        "test regulation fixture" in passage.citation.lower() for passage in results
    )
    assert all(passage.document_id == document.id for passage in results)
