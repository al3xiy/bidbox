from __future__ import annotations

import re
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from ..schemas import DocumentKind, ReviewStatus
from ..seed import seed_synthetic

router = APIRouter(prefix="/ui/api")

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
ALLOWED_SUFFIXES = {".pdf", ".txt", ".md", ".text"}


class DecisionRequest(BaseModel):
    item_id: str = Field(min_length=1)
    decision: str = Field(pattern="^(approved|rejected)$")
    reason: str = Field(min_length=3, max_length=2000)


def _enrich_queue(context, tender_id: str) -> list[dict]:
    items = []
    for item in context.repo.list_review_items(tender_id=tender_id):
        supplier = context.repo.get_supplier(item["supplier_id"]) if item["supplier_id"] else None
        requirement = (
            context.repo.get_requirement(item["tender_id"], item["requirement_id"])
            if item["requirement_id"]
            else None
        )
        item = dict(item)
        item["supplier_label"] = supplier["label"] if supplier else ""
        item["supplier_name"] = supplier["name"] if supplier else ""
        item["req_id"] = requirement["req_id"] if requirement else ""
        item["req_text"] = requirement["text"] if requirement else ""
        items.append(item)
    return items


def _enrich_findings(context, tender_id: str, run_id: str | None) -> tuple[list[dict], dict]:
    counts = {"met": 0, "missing": 0, "unclear": 0}
    findings = []
    for finding in context.repo.list_findings(tender_id, run_id=run_id):
        supplier = context.repo.get_supplier(finding["supplier_id"])
        requirement = context.repo.get_requirement(tender_id, finding["requirement_id"])
        finding = dict(finding)
        finding["supplier_label"] = supplier["label"] if supplier else ""
        finding["supplier_name"] = supplier["name"] if supplier else ""
        finding["req_id"] = requirement["req_id"] if requirement else ""
        finding["req_text"] = requirement["text"] if requirement else ""
        counts[finding["verdict"]] = counts.get(finding["verdict"], 0) + 1
        findings.append(finding)
    findings.sort(key=lambda item: (item["supplier_label"], _req_number(item["req_id"])))
    return findings, counts


def _req_number(req_id: str) -> int:
    digits = "".join(character for character in req_id if character.isdigit())
    return int(digits) if digits else 0


@router.get("/state")
async def state(request: Request, tender_id: str = "T-001"):
    context = request.app.state.context
    tender = context.repo.get_tender(tender_id)
    if tender is None:
        tenders = context.repo.list_tenders()
        tender_id = tenders[0]["id"] if tenders else tender_id
        tender = context.repo.get_tender(tender_id)
    run_id = context.repo.latest_run(tender_id)
    findings, counts = _enrich_findings(context, tender_id, run_id)
    verification = context.audit.verify()
    return {
        "tenders": context.repo.list_tenders(),
        "tender_id": tender_id,
        "tender": tender,
        "suppliers": context.repo.list_suppliers(tender_id),
        "requirements": len(context.repo.list_requirements(tender_id)),
        "run_id": run_id,
        "findings": findings,
        "counts": counts,
        "queue": _enrich_queue(context, tender_id),
        "reports": context.repo.list_reports(tender_id),
        "audit": {
            "verification": verification.__dict__,
            "entries": [
                dict(row)
                for row in context.db.query_all(
                    "SELECT * FROM audit_log ORDER BY seq DESC LIMIT 100"
                )
            ],
        },
    }


@router.post("/seed")
async def seed(request: Request, include_adversarial: bool = True):
    context = request.app.state.context
    try:
        result = await seed_synthetic(
            context, include_adversarial=include_adversarial, regulations=True
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"seed failed: {exc}") from exc
    return result


@router.post("/decision")
async def decision(request: Request, payload: DecisionRequest):
    context = request.app.state.context
    item = context.repo.get_review_item(payload.item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="review item not found")
    if item["status"] != ReviewStatus.OPEN.value:
        raise HTTPException(status_code=409, detail=f"item is already {item['status']}")
    status = ReviewStatus(payload.decision)
    officer = context.settings.officer_id
    updated = context.repo.decide_review_item(
        item["id"], status=status, reason=payload.reason, decided_by=officer
    )
    context.audit.append(
        actor_type="officer",
        actor_id=officer,
        action=f"officer_{status.value}",
        target_type="review_item",
        target_id=item["id"],
        input_summary={"decision": status.value, "reason": payload.reason},
        output_summary={"tender_id": item["tender_id"], "finding_id": item["finding_id"]},
    )
    context.audit.append(
        actor_type="officer",
        actor_id=officer,
        action=f"officer_{status.value}",
        target_type="tender",
        target_id=item["tender_id"],
        input_summary={"review_item": item["id"], "reason": payload.reason},
        output_summary={"decision": status.value},
    )
    return updated


@router.get("/audit")
async def audit(request: Request, tender_id: str | None = None, limit: int = 100):
    context = request.app.state.context
    if tender_id:
        rows = context.db.query_all(
            """SELECT * FROM audit_log
               WHERE target_id = ? OR input_summary LIKE ? OR output_summary LIKE ?
               ORDER BY seq DESC LIMIT ?""",
            (tender_id, f"%{tender_id}%", f"%{tender_id}%", limit),
        )
    else:
        rows = context.db.query_all(
            "SELECT * FROM audit_log ORDER BY seq DESC LIMIT ?", (limit,)
        )
    return {
        "verification": context.audit.verify().__dict__,
        "entries": [dict(row) for row in rows],
    }


@router.get("/report/{report_id}/download", response_class=PlainTextResponse)
async def download_report(request: Request, report_id: str):
    report = request.app.state.context.repo.get_report(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="report not found")
    return PlainTextResponse(
        report["markdown"],
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="evaluation-{report_id}.md"'},
    )


def _read_upload(upload: UploadFile) -> tuple[str, bytes]:
    filename = Path(upload.filename or "upload.txt").name
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise HTTPException(
            status_code=400,
            detail=f"unsupported file type for {filename}; use PDF, TXT or MD",
        )
    content = upload.file.read()
    if not content:
        raise HTTPException(status_code=400, detail=f"{filename} is empty")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"{filename} is larger than 25 MB")
    return filename, content


def _next_supplier_label(context, tender_id: str) -> str:
    numbers = []
    for supplier in context.repo.list_suppliers(tender_id):
        digits = re.sub(r"\D", "", supplier["label"] or "")
        if digits:
            numbers.append(int(digits))
    return f"S{max(numbers or [0]) + 1}"


@router.post("/tenders")
async def upload_tender(
    request: Request,
    file: UploadFile = File(...),
    tender_id: str = Form(...),
    title: str = Form(""),
):
    context = request.app.state.context
    tender_id = tender_id.strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]{2,40}", tender_id):
        raise HTTPException(
            status_code=400,
            detail="tender id must be 2-40 characters using letters, numbers, _ or -",
        )
    if context.repo.get_tender(tender_id) is not None:
        raise HTTPException(status_code=409, detail=f"tender {tender_id} already exists")
    filename, content = _read_upload(file)
    document_title = title.strip() or Path(filename).stem.replace("_", " ").title()
    try:
        document = await context.ingestor.ingest_bytes(
            content,
            filename=filename,
            kind=DocumentKind.TENDER,
            title=document_title,
            tender_id=tender_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    context.repo.create_tender(tender_id, document_title, "", document.id)
    context.audit.append(
        actor_type="officer",
        actor_id=context.settings.officer_id,
        action="upload_tender",
        target_type="tender",
        target_id=tender_id,
        input_summary={"filename": filename},
        output_summary={"document_id": document.id, "passages": document.passages},
    )
    return {
        "tender": context.repo.get_tender(tender_id),
        "document": document.model_dump(mode="json"),
    }


@router.post("/suppliers")
async def upload_supplier(
    request: Request,
    tender_id: str = Form(...),
    name: str = Form(...),
    files: list[UploadFile] = File(...),
):
    context = request.app.state.context
    tender = context.repo.get_tender(tender_id)
    if tender is None:
        raise HTTPException(status_code=404, detail=f"tender {tender_id} not found")
    company_name = name.strip()
    if not company_name:
        raise HTTPException(status_code=400, detail="supplier name is required")
    if not files:
        raise HTTPException(status_code=400, detail="upload at least one supplier document")
    prepared = [_read_upload(upload) for upload in files]
    label = _next_supplier_label(context, tender_id)
    supplier_id = str(uuid.uuid4())
    context.repo.upsert_supplier(
        supplier_id=supplier_id,
        tender_id=tender_id,
        label=label,
        name=company_name,
    )
    documents = []
    errors = []
    for filename, content in prepared:
        try:
            document = await context.ingestor.ingest_bytes(
                content,
                filename=filename,
                kind=DocumentKind.SUPPLIER,
                title=f"{label} — {company_name}",
                tender_id=tender_id,
                supplier_id=supplier_id,
            )
        except ValueError as exc:
            errors.append(f"{filename}: {exc}")
            continue
        documents.append(document.model_dump(mode="json"))
    if not documents:
        context.db.execute("DELETE FROM suppliers WHERE id = ?", (supplier_id,))
        raise HTTPException(
            status_code=400,
            detail="; ".join(errors) or "no supplier documents could be ingested",
        )
    context.audit.append(
        actor_type="officer",
        actor_id=context.settings.officer_id,
        action="upload_supplier",
        target_type="supplier",
        target_id=supplier_id,
        input_summary={"tender_id": tender_id, "label": label, "files": [name for name, _ in prepared]},
        output_summary={"documents": len(documents), "errors": errors},
    )
    return {
        "supplier": context.repo.get_supplier(supplier_id),
        "documents": documents,
        "errors": errors,
    }


@router.post("/regulations")
async def upload_regulation(
    request: Request,
    file: UploadFile = File(...),
    title: str = Form(""),
):
    context = request.app.state.context
    filename, content = _read_upload(file)
    document_title = title.strip() or Path(filename).stem.replace("_", " ").title()
    try:
        document = await context.ingestor.ingest_bytes(
            content,
            filename=filename,
            kind=DocumentKind.REGULATION,
            title=document_title,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    context.audit.append(
        actor_type="officer",
        actor_id=context.settings.officer_id,
        action="upload_regulation",
        target_type="document",
        target_id=document.id,
        input_summary={"filename": filename},
        output_summary={"title": document.title, "passages": document.passages},
    )
    return document.model_dump(mode="json")
