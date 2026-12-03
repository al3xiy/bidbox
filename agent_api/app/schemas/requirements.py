from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .enums import RequirementCategory

REQ_ID_PATTERN = re.compile(r"^[A-Za-z]{0,4}[-_]?\d+[A-Za-z]?$")


class RequirementDraft(BaseModel):
    """A single requirement produced by the model, before it is stored."""

    model_config = ConfigDict(extra="forbid")

    req_id: str = Field(min_length=1, max_length=32)
    text: str = Field(min_length=8, max_length=2000)
    category: RequirementCategory
    mandatory: bool = True
    evidence_needed: str = Field(default="", max_length=500)
    source_page: int | None = Field(default=None, ge=1)
    source_section: str | None = Field(default=None, max_length=200)

    @field_validator("req_id")
    @classmethod
    def validate_req_id(cls, value: str) -> str:
        value = value.strip()
        if not REQ_ID_PATTERN.match(value):
            raise ValueError("requirement id must look like R1, R-01 or MAND-3")
        return value.upper()


class RequirementExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tender_id: str
    requirements: list[RequirementDraft] = Field(default_factory=list, max_length=80)
    notes: str = Field(default="", max_length=1000)

    @field_validator("requirements")
    @classmethod
    def unique_ids(cls, value: list[RequirementDraft]) -> list[RequirementDraft]:
        seen: set[str] = set()
        for requirement in value:
            if requirement.req_id in seen:
                raise ValueError(f"duplicate requirement id {requirement.req_id}")
            seen.add(requirement.req_id)
        return value


class StoredRequirement(RequirementDraft):
    id: str
    tender_id: str
