from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from .enums import DocumentKind, EscalationReason


class IngestDocumentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=300)
    kind: DocumentKind
    title: str = Field(min_length=1, max_length=300)
    tender_id: str | None = None
    supplier_id: str | None = None
    text: str | None = Field(default=None, description="Plain text content, if not from a file")
    path: str | None = Field(default=None, description="Path under the data directory")


class ExtractRequirementsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tender_id: str


class RetrieveRegulationsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=3, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=20)


class CheckComplianceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tender_id: str
    supplier_id: str
    requirement_id: str


class EvaluateSupplierInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tender_id: str
    supplier_id: str


class EscalateToHumanInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tender_id: str
    supplier_id: str | None = None
    requirement_id: str | None = None
    finding_id: str | None = None
    reason: EscalationReason
    explanation: str = Field(min_length=5, max_length=2000)
    evidence: str = Field(default="", max_length=4000)
    regulation_refs: list[str] = Field(default_factory=list, max_length=20)


class GenerateReportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tender_id: str


class AuditSummaryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tender_id: str | None = None
    limit: int = Field(default=25, ge=1, le=200)


class WebLookupInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=3, max_length=500)
