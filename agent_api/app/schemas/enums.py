from __future__ import annotations

from enum import StrEnum


class DocumentKind(StrEnum):
    TENDER = "tender"
    SUPPLIER = "supplier"
    REGULATION = "regulation"
    OTHER = "other"


class RequirementCategory(StrEnum):
    MANDATORY_DOCUMENT = "mandatory_document"
    TECHNICAL = "technical"
    FINANCIAL = "financial"
    LEGAL = "legal"
    DECLARATION = "declaration"
    RESERVATION = "reservation"
    OTHER = "other"


class Verdict(StrEnum):
    MET = "met"
    MISSING = "missing"
    UNCLEAR = "unclear"


class ReviewStatus(StrEnum):
    OPEN = "open"
    APPROVED = "approved"
    REJECTED = "rejected"


class EscalationReason(StrEnum):
    UNCLEAR = "unclear"
    LOW_CONFIDENCE = "low_confidence"
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    EXPIRED_DOCUMENT = "expired_document"
    NEAR_EXPIRY = "near_expiry"
    IDENTITY_MISMATCH = "identity_mismatch"
    AMBIGUOUS_REQUIREMENT = "ambiguous_requirement"
    PROMPT_INJECTION = "prompt_injection"
    INVALID_MODEL_OUTPUT = "invalid_model_output"
    MANUAL = "manual"
