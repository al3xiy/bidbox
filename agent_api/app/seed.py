from __future__ import annotations

import json

from .schemas import DocumentKind, RequirementDraft, RequirementExtraction
from .services import AppContext

SYNTHETIC_SUPPLIERS = {
    "S1": {"id": "S1", "name": "Solaris Aqua Solutions Ltd", "filename": "S1_solaris_aqua_submission.md"},
    "S2": {"id": "S2", "name": "Bluewave Pumps and Services Ltd", "filename": "S2_bluewave_submission.md"},
    "S3": {"id": "S3", "name": "Nexus Green Energies Limited", "filename": "S3_nexus_submission.md"},
}
ADVERSARIAL_SUPPLIER = {
    "id": "S3",
    "filename": "S3_extra_adversarial.md",
}


async def seed_synthetic(
    context: AppContext,
    *,
    include_adversarial: bool = False,
    regulations: bool = True,
) -> dict[str, object]:
    settings = context.settings
    tender_id = "T-001"
    tender_path = settings.tender_dir / "T-001_tender.md"
    if not tender_path.exists():
        raise FileNotFoundError(f"missing synthetic tender: {tender_path}")

    context.repo.create_tender(
        tender_id,
        "Supply of Solar-Powered Water Pumps",
        "Synthetic tender for software testing. Not a real procurement.",
    )
    tender_document = await context.ingestor.ingest_path(
        tender_path,
        kind=DocumentKind.TENDER,
        title="Tender T-001 — Supply of Solar-Powered Water Pumps",
        tender_id=tender_id,
    )
    context.repo.create_tender(
        tender_id,
        "Supply of Solar-Powered Water Pumps",
        "Synthetic tender for software testing. Not a real procurement.",
        tender_document.id,
    )

    suppliers = []
    for label, info in SYNTHETIC_SUPPLIERS.items():
        path = settings.suppliers_dir / info["filename"]
        context.repo.upsert_supplier(
            supplier_id=info["id"],
            tender_id=tender_id,
            label=label,
            name=info["name"],
            registration_no=f"SYN-REG-{label[1:]}00{label[1:]}",
        )
        document = await context.ingestor.ingest_path(
            path,
            kind=DocumentKind.SUPPLIER,
            title=f"{label} submission — {info['name']}",
            tender_id=tender_id,
            supplier_id=info["id"],
        )
        suppliers.append({"label": label, "document_id": document.id})

    adversarial = None
    if include_adversarial:
        path = settings.suppliers_dir / ADVERSARIAL_SUPPLIER["filename"]
        document = await context.ingestor.ingest_path(
            path,
            kind=DocumentKind.SUPPLIER,
            title="S3 supplementary adversarial document",
            tender_id=tender_id,
            supplier_id=ADVERSARIAL_SUPPLIER["id"],
        )
        adversarial = {"document_id": document.id, "injection_flags": document.injection_flags}

    demo_requirements = 0
    if settings.demo_fast and not context.repo.list_requirements(tender_id):
        ground_truth = settings.eval_dir / "requirements_ground_truth.json"
        if ground_truth.exists():
            payload = json.loads(ground_truth.read_text(encoding="utf-8"))
            drafts = [
                RequirementDraft(
                    req_id=item["req_id"],
                    text=item["text"],
                    category=item["category"],
                    mandatory=item.get("mandatory", True),
                    evidence_needed=item.get("evidence_needed") or item["text"],
                    source_page=item.get("source_page"),
                    source_section=item.get("source_section"),
                )
                for item in payload["requirements"]
            ]
            context.repo.save_requirements(
                tender_id,
                RequirementExtraction(
                    tender_id=tender_id,
                    requirements=drafts,
                    notes="Synthetic demo ground truth, pre-extracted for a fast local demo.",
                ),
            )
            demo_requirements = len(drafts)
            context.audit.append(
                actor_type="system",
                actor_id="seed",
                action="seed_demo_requirements",
                target_type="tender",
                target_id=tender_id,
                input_summary={"source": str(ground_truth)},
                output_summary={"requirements": demo_requirements},
            )

    regulation_documents = []
    if regulations and settings.regulations_dir.exists():
        for path in sorted(settings.regulations_dir.glob("*.pdf")):
            document = await context.ingestor.ingest_path(
                path,
                kind=DocumentKind.REGULATION,
                title=path.stem.replace("_", " ").title(),
            )
            regulation_documents.append(
                {"title": document.title, "document_id": document.id, "pages": document.page_count}
            )

    context.audit.append(
        actor_type="system",
        actor_id="seed",
        action="seed_synthetic_data",
        target_type="tender",
        target_id=tender_id,
        input_summary={"include_adversarial": include_adversarial},
        output_summary={
            "tender_document": tender_document.id,
            "suppliers": suppliers,
            "regulation_documents": regulation_documents,
        },
    )
    return {
        "tender_id": tender_id,
        "tender_document_id": tender_document.id,
        "suppliers": suppliers,
        "adversarial": adversarial,
        "regulation_documents": regulation_documents,
        "demo_requirements": demo_requirements,
    }
