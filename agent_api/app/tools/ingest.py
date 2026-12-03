from __future__ import annotations

import json
from pathlib import Path

from ..ingestion import RawDocument
from ..schemas import DocumentKind
from ..schemas.tools import IngestDocumentInput
from .base import Tool, ToolContext, ToolResult


async def ingest_document(payload: IngestDocumentInput, context: ToolContext) -> ToolResult:
    settings = context.settings
    source_path: Path | None = None
    suffix = Path(payload.filename).suffix.lower()

    if payload.path:
        candidate = Path(payload.path)
        if not candidate.is_absolute():
            candidate = settings.data_dir / candidate
        resolved = candidate.resolve()
        data_root = settings.data_dir.resolve()
        if not resolved.is_relative_to(data_root):
            raise ValueError("path must be inside the configured data directory")
        if not resolved.exists():
            raise ValueError(f"file not found: {resolved}")
        source_path = resolved

    if payload.text is None and source_path is None:
        raise ValueError("provide either text or path")

    if payload.kind == DocumentKind.TENDER and payload.tender_id:
        context.repo.create_tender(payload.tender_id, payload.title)

    if payload.kind == DocumentKind.SUPPLIER and payload.supplier_id:
        supplier = context.repo.get_supplier(payload.supplier_id)
        if supplier is None:
            raise ValueError(f"supplier must exist before ingesting: {payload.supplier_id}")

    if source_path is not None:
        document = await context.ingestor.ingest_path(
            source_path,
            kind=payload.kind,
            title=payload.title,
            tender_id=payload.tender_id,
            supplier_id=payload.supplier_id,
        )
    else:
        raw = RawDocument(
            pages=[(None, payload.text or "")],
            mime_type="application/pdf" if suffix == ".pdf" else "text/plain",
        )
        document = await context.ingestor.ingest_raw(
            raw,
            filename=payload.filename,
            kind=payload.kind,
            title=payload.title,
            tender_id=payload.tender_id,
            supplier_id=payload.supplier_id,
        )

    if payload.kind == DocumentKind.TENDER and payload.tender_id:
        tender = context.repo.get_tender(payload.tender_id)
        if tender and not tender.get("document_id"):
            context.repo.create_tender(
                payload.tender_id, payload.title, tender.get("description", ""), document.id
            )

    return ToolResult(
        content=json.dumps(document.model_dump(mode="json"), indent=2),
        data=document.model_dump(mode="json"),
    )


TOOL = Tool(
    name="ingest_document",
    description=(
        "Ingest a tender, supplier submission or regulation document. Idempotent by file "
        "content hash. Provide text directly or a path inside the data directory."
    ),
    input_model=IngestDocumentInput,
    handler=ingest_document,
)
