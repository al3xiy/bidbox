from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from .enums import DocumentKind


class Passage(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    document_id: str
    collection: str
    text: str = Field(min_length=1)
    page: int | None = None
    section: str | None = None
    chunk_index: int = Field(ge=0)


class IngestedDocument(BaseModel):
    id: str
    sha256: str
    kind: DocumentKind
    title: str
    filename: str
    mime_type: str
    tender_id: str | None = None
    supplier_id: str | None = None
    page_count: int = 0
    passages: int = 0
    injection_flags: list[str] = Field(default_factory=list)
    duplicate: bool = False


class RetrievedPassage(BaseModel):
    passage_id: str
    document_id: str
    document_title: str = ""
    citation: str = ""
    section: str | None = None
    page: int | None = None
    text: str
    score: float = 0.0
    source: str = "local"
    external: bool = False
