from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .enums import EscalationReason, ReviewStatus, Verdict


class ComplianceVerdict(BaseModel):
    """Strict shape returned by the model and by the checker tool.

    Guardrail G3: a `met` verdict must quote evidence and name its document.
    A `missing` verdict must say what was searched. An `unclear` verdict must
    explain why it could not be decided.
    """

    model_config = ConfigDict(extra="forbid")

    verdict: Verdict
    evidence_quote: str = Field(default="", max_length=4000)
    document_ref: str = Field(default="", max_length=300)
    page: int | None = Field(default=None, ge=1)
    confidence: float = Field(ge=0.0, le=1.0)
    searched_statement: str = Field(default="", max_length=1000)
    rationale: str = Field(default="", max_length=2000)
    injection_suspected: bool = False

    @model_validator(mode="after")
    def enforce_evidence_rules(self) -> ComplianceVerdict:
        if self.verdict == Verdict.MET:
            if not self.evidence_quote.strip():
                raise ValueError("met verdict requires a verbatim evidence_quote")
            if not self.document_ref.strip():
                raise ValueError("met verdict requires a document_ref")
        elif self.verdict == Verdict.MISSING:
            if not self.searched_statement.strip():
                raise ValueError("missing verdict requires a searched_statement")
        elif self.verdict == Verdict.UNCLEAR:
            if not self.rationale.strip():
                raise ValueError("unclear verdict requires a rationale")
        return self


class StoredFinding(BaseModel):
    id: str
    run_id: str
    tender_id: str
    supplier_id: str
    requirement_id: str
    verdict: Verdict
    evidence_quote: str
    document_ref: str
    page: int | None
    confidence: float
    searched_statement: str
    rationale: str
    injection_suspected: bool
    regulation_refs: list[str] = Field(default_factory=list)


class FindingRegulation(BaseModel):
    passage_id: str
    citation: str
    section: str | None = None
    text: str
    score: float = 0.0


class ReviewItem(BaseModel):
    id: str
    tender_id: str
    supplier_id: str | None = None
    requirement_id: str | None = None
    finding_id: str | None = None
    reason: str
    evidence: str = ""
    regulation_refs: list[str] = Field(default_factory=list)
    status: ReviewStatus = ReviewStatus.OPEN
    decision: str | None = None
    decision_reason: str | None = None
    decided_by: str | None = None
    decided_at: str | None = None
    created_at: str = ""


class EscalationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tender_id: str
    supplier_id: str | None = None
    requirement_id: str | None = None
    finding_id: str | None = None
    reason: EscalationReason
    explanation: str = Field(min_length=5, max_length=2000)
    evidence: str = Field(default="", max_length=4000)
    regulation_refs: list[str] = Field(default_factory=list, max_length=20)
