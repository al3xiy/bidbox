from __future__ import annotations

import hashlib
import re
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile

from ..schemas import DocumentKind
from .deps import require_api_key

router = APIRouter(prefix="/upload", dependencies=[Depends(require_api_key)])
MAX_BYTES = 25 * 1024 * 1024


def _read(upload: UploadFile) -> bytes:
    content = upload.file.read()
    if not content:
        raise HTTPException(status_code=400, detail="empty file")
    if len(content) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="file too large")
    return content


def _store(request: Request, content: bytes, filename: str) -> Path:
    settings = request.app.state.context.settings
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(filename).name)
    digest = hashlib.sha256(content).hexdigest()[:16]
    destination = settings.upload_dir / f"{digest}-{safe_name}"
    if not destination.exists():
        destination.write_bytes(content)
    return destination


@router.post("/document")
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    kind: DocumentKind = Form(...),
    title: str | None = Form(default=None),
    tender_id: str | None = Form(default=None),
    supplier_id: str | None = Form(default=None),
):
    context = request.app.state.context
    content = _read(file)
    filename = file.filename or "upload.txt"
    _store(request, content, filename)
    document_title = title or Path(filename).stem.replace("_", " ").title()

    if kind == DocumentKind.TENDER:
        if not tender_id:
            raise HTTPException(status_code=400, detail="tender_id is required")
        if context.repo.get_tender(tender_id) is None:
            context.repo.create_tender(tender_id, document_title or tender_id)
    if kind == DocumentKind.SUPPLIER:
        if not tender_id or not supplier_id:
            raise HTTPException(
                status_code=400, detail="tender_id and supplier_id are required"
            )
        if context.repo.get_tender(tender_id) is None:
            raise HTTPException(status_code=404, detail="tender not found")
        supplier = context.repo.resolve_supplier(tender_id, supplier_id)
        if supplier is None:
            context.repo.upsert_supplier(
                supplier_id=supplier_id,
                tender_id=tender_id,
                label=supplier_id,
                name=document_title,
            )
        else:
            supplier_id = supplier["id"]

    try:
        document = await context.ingestor.ingest_bytes(
            content,
            filename=filename,
            kind=kind,
            title=document_title,
            tender_id=tender_id,
            supplier_id=supplier_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if kind == DocumentKind.TENDER and tender_id:
        tender = context.repo.get_tender(tender_id)
        if tender and not tender.get("document_id"):
            context.repo.create_tender(
                tender_id,
                tender["title"],
                tender.get("description", ""),
                document.id,
            )

    context.audit.append(
        actor_type="officer",
        actor_id=request.headers.get("x-officer-id", context.settings.officer_id),
        action="upload_document",
        target_type="document",
        target_id=document.id,
        input_summary={"filename": filename, "kind": kind.value},
        output_summary=document.model_dump(mode="json"),
    )
    return document.model_dump(mode="json")


@router.post("/tender")
async def upload_tender(
    request: Request,
    file: UploadFile = File(...),
    tender_id: str = Form(...),
    title: str | None = Form(default=None),
):
    return await upload_document(
        request,
        file=file,
        kind=DocumentKind.TENDER,
        title=title,
        tender_id=tender_id,
        supplier_id=None,
    )


@router.post("/supplier")
async def upload_supplier(
    request: Request,
    file: UploadFile = File(...),
    tender_id: str = Form(...),
    supplier_id: str = Form(...),
    title: str | None = Form(default=None),
):
    return await upload_document(
        request,
        file=file,
        kind=DocumentKind.SUPPLIER,
        title=title,
        tender_id=tender_id,
        supplier_id=supplier_id,
    )


@router.post("/regulation")
async def upload_regulation(
    request: Request,
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
):
    return await upload_document(
        request,
        file=file,
        kind=DocumentKind.REGULATION,
        title=title,
        tender_id=None,
        supplier_id=None,
    )
