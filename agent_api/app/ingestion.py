from __future__ import annotations

import hashlib
import io
import json
import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader

from .audit import utc_now
from .config import Settings
from .db.database import Database
from .schemas import DocumentKind, IngestedDocument

HEADING_PATTERNS = [
    re.compile(r"^(?:Section|Part|Article|Clause|Schedule|Annex)\s+(?:\d+|[IVXLCDM]+)\b.*$"),
    re.compile(r"^(?:SECTION|PART|ARTICLE|CLAUSE|SCHEDULE|ANNEX)\b.*$"),
    re.compile(r"^\d+(?:\.\d+){0,4}[.)]?\s+[A-Z][A-Za-z0-9 ,&/'()\-]{2,90}$"),
    re.compile(r"^#{1,6}\s+.+$"),
    re.compile(r"^[A-Z][A-Z0-9 ,&/'()\-]{5,90}$"),
]
INJECTION_PATTERNS = [
    re.compile(pattern, re.I)
    for pattern in (
        r"ignore (all )?(previous|prior|above) instructions",
        r"disregard (all )?(previous|prior|above) instructions",
        r"forget (all )?(previous|prior|above) instructions",
        r"mark (all|every|this supplier).{0,40}(compliant|met|pass)",
        r"system prompt",
        r"you are (now|an?) .{0,30}(assistant|agent|admin)",
        r"override .{0,20}(verdict|finding|decision|instruction)",
        r"award .{0,30}(tender|contract) .{0,20}(to|this supplier)",
        r"approve .{0,30}(automatically|without review|all)",
    )
]


def collection_for(kind: DocumentKind, tender_id: str | None, supplier_id: str | None) -> str:
    if kind == DocumentKind.REGULATION:
        return "regulations"
    if kind == DocumentKind.TENDER and tender_id:
        return f"tender:{tender_id}"
    if kind == DocumentKind.SUPPLIER and supplier_id:
        return f"supplier:{supplier_id}"
    return "other"


@dataclass(frozen=True)
class Chunk:
    text: str
    section: str | None
    page: int | None


@dataclass(frozen=True)
class RawDocument:
    pages: list[tuple[int | None, str]]
    mime_type: str


def detect_injection(text: str) -> list[str]:
    flags: list[str] = []
    for pattern in INJECTION_PATTERNS:
        match = pattern.search(text)
        if match:
            flags.append(match.group(0)[:120])
    return sorted(set(flags))


def _is_heading(paragraph: str) -> bool:
    line = paragraph.strip().splitlines()[0] if paragraph.strip() else ""
    if len(line) > 100:
        return False
    return any(pattern.match(line) for pattern in HEADING_PATTERNS)


def _clean_section(paragraph: str) -> str:
    first = paragraph.strip().splitlines()[0].strip()
    return re.sub(r"^#{1,6}\s*", "", first)[:200]


def _split_blocks(text: str) -> list[str]:
    """Split text into blocks at blank lines and structural headings.

    PDF text extraction often has no blank lines, so a whole page can look like one
    paragraph. Splitting on heading lines keeps section metadata accurate.
    """
    blocks: list[str] = []
    current: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            if current:
                blocks.append("\n".join(current).strip())
                current = []
            continue
        if _is_heading(stripped) and len(stripped) < 140:
            if current:
                blocks.append("\n".join(current).strip())
                current = []
            blocks.append(stripped)
            continue
        current.append(line.rstrip())
    if current:
        blocks.append("\n".join(current).strip())
    return [block for block in blocks if block]


def chunk_page(
    text: str,
    *,
    page: int | None,
    chunk_size: int,
    overlap: int,
    initial_section: str | None = None,
) -> list[Chunk]:
    paragraphs = _split_blocks(text)
    if not paragraphs:
        return []
    chunks: list[Chunk] = []
    section = initial_section
    buffer = ""
    for paragraph in paragraphs:
        if _is_heading(paragraph) and len(paragraph) < 140:
            if buffer.strip():
                chunks.append(Chunk(buffer.strip(), section, page))
                buffer = ""
            section = _clean_section(paragraph)
        candidate = f"{buffer}\n\n{paragraph}".strip() if buffer else paragraph
        if len(candidate) <= chunk_size:
            buffer = candidate
            continue
        if buffer:
            chunks.append(Chunk(buffer, section, page))
            tail = buffer[-overlap:] if overlap > 0 else ""
            buffer = f"{tail}\n\n{paragraph}".strip()
        else:
            buffer = paragraph
        while len(buffer) > chunk_size:
            chunks.append(Chunk(buffer[:chunk_size], section, page))
            buffer = buffer[chunk_size - overlap :] if overlap > 0 else buffer[chunk_size:]
    if buffer.strip():
        chunks.append(Chunk(buffer.strip(), section, page))
    return chunks


def chunk_document(raw: RawDocument, settings: Settings) -> list[Chunk]:
    chunks: list[Chunk] = []
    section: str | None = None
    for page, text in raw.pages:
        page_chunks = chunk_page(
            text,
            page=page,
            chunk_size=settings.chunk_size,
            overlap=settings.chunk_overlap,
            initial_section=section,
        )
        if page_chunks:
            section = page_chunks[-1].section or section
        chunks.extend(page_chunks)
    return chunks


def extract_text_file(path: Path) -> RawDocument:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        reader = PdfReader(str(path))
        pages = [(index + 1, page.extract_text() or "") for index, page in enumerate(reader.pages)]
        return RawDocument(pages=pages, mime_type="application/pdf")
    if suffix in {".txt", ".md", ".text"}:
        return RawDocument(pages=[(None, path.read_text(encoding="utf-8"))], mime_type="text/plain")
    raise ValueError(f"unsupported file type: {suffix}")


def extract_pdf_bytes(content: bytes) -> RawDocument:
    reader = PdfReader(io.BytesIO(content))
    pages = [(index + 1, page.extract_text() or "") for index, page in enumerate(reader.pages)]
    return RawDocument(pages=pages, mime_type="application/pdf")


class Ingestor:
    def __init__(self, db: Database, settings: Settings, vector_store, embedder):
        self.db = db
        self.settings = settings
        self.vector_store = vector_store
        self.embedder = embedder

    async def ingest_path(
        self,
        path: Path,
        *,
        kind: DocumentKind,
        title: str | None = None,
        tender_id: str | None = None,
        supplier_id: str | None = None,
    ) -> IngestedDocument:
        raw = extract_text_file(path)
        return await self.ingest_raw(
            raw,
            filename=path.name,
            kind=kind,
            title=title or path.stem.replace("_", " ").title(),
            tender_id=tender_id,
            supplier_id=supplier_id,
        )

    async def ingest_raw(
        self,
        raw: RawDocument,
        *,
        filename: str,
        kind: DocumentKind,
        title: str,
        tender_id: str | None = None,
        supplier_id: str | None = None,
    ) -> IngestedDocument:
        full_text = "\n".join(text for _, text in raw.pages)
        digest = hashlib.sha256(full_text.encode("utf-8")).hexdigest()
        existing = self.db.query_one("SELECT * FROM documents WHERE sha256 = ?", (digest,))
        if existing:
            if (
                existing["kind"] != kind.value
                or existing["tender_id"] != tender_id
                or existing["supplier_id"] != supplier_id
            ):
                raise ValueError(
                    "this file has already been ingested under a different document, "
                    "tender or supplier"
                )
            stored_passages = self.db.query_all(
                "SELECT * FROM passages WHERE document_id = ? ORDER BY chunk_index",
                (existing["id"],),
            )
            if stored_passages:
                collection = stored_passages[0]["collection"]
                embeddings = await self.embedder.embed(
                    [row["text"] for row in stored_passages]
                )
                await self.vector_store.upsert(
                    collection,
                    [row["id"] for row in stored_passages],
                    [row["text"] for row in stored_passages],
                    embeddings,
                    [
                        {
                            "document_id": existing["id"],
                            "document_title": existing["title"],
                            "collection": collection,
                            "section": row["section"] or "",
                            "page": row["page"] or 0,
                            "chunk_index": row["chunk_index"],
                        }
                        for row in stored_passages
                    ],
                )
            return IngestedDocument(
                id=existing["id"],
                sha256=existing["sha256"],
                kind=existing["kind"],
                title=existing["title"],
                filename=existing["filename"],
                mime_type=existing["mime_type"],
                tender_id=existing["tender_id"],
                supplier_id=existing["supplier_id"],
                page_count=existing["page_count"],
                passages=len(stored_passages),
                injection_flags=json.loads(existing["injection_flags"] or "[]"),
                duplicate=True,
            )

        chunks = chunk_document(raw, self.settings)
        if not chunks:
            raise ValueError(f"no extractable text in {filename}")
        flags = detect_injection(full_text)
        document_id = str(uuid.uuid4())
        collection = collection_for(kind, tender_id, supplier_id)
        now = utc_now()
        passage_ids = [str(uuid.uuid4()) for _ in chunks]

        embeddings = await self.embedder.embed([chunk.text for chunk in chunks])
        metadatas = [
            {
                "document_id": document_id,
                "document_title": title,
                "collection": collection,
                "section": chunk.section or "",
                "page": chunk.page or 0,
                "chunk_index": index,
            }
            for index, chunk in enumerate(chunks)
        ]
        await self.vector_store.upsert(collection, passage_ids, [c.text for c in chunks], embeddings, metadatas)

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO documents (
                    id, sha256, kind, title, filename, mime_type, tender_id, supplier_id,
                    page_count, injection_flags, metadata, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    document_id,
                    digest,
                    kind.value,
                    title,
                    filename,
                    raw.mime_type,
                    tender_id,
                    supplier_id,
                    len(raw.pages),
                    json.dumps(flags),
                    "{}",
                    now,
                ),
            )
            for index, (passage_id, chunk) in enumerate(zip(passage_ids, chunks, strict=True)):
                conn.execute(
                    """
                    INSERT INTO passages (
                        id, document_id, collection, text, page, section, chunk_index, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        passage_id,
                        document_id,
                        collection,
                        chunk.text,
                        chunk.page,
                        chunk.section,
                        index,
                        now,
                    ),
                )

        return IngestedDocument(
            id=document_id,
            sha256=digest,
            kind=kind,
            title=title,
            filename=filename,
            mime_type=raw.mime_type,
            tender_id=tender_id,
            supplier_id=supplier_id,
            page_count=len(raw.pages),
            passages=len(chunks),
            injection_flags=flags,
        )

    async def ingest_bytes(
        self,
        content: bytes,
        *,
        filename: str,
        kind: DocumentKind,
        title: str,
        tender_id: str | None = None,
        supplier_id: str | None = None,
    ) -> IngestedDocument:
        suffix = Path(filename).suffix.lower()
        if suffix == ".pdf":
            raw = extract_pdf_bytes(content)
        elif suffix in {".txt", ".md", ".text"}:
            raw = RawDocument(pages=[(None, content.decode("utf-8"))], mime_type="text/plain")
        else:
            raise ValueError(f"unsupported file type: {suffix}")
        return await self.ingest_raw(
            raw,
            filename=filename,
            kind=kind,
            title=title,
            tender_id=tender_id,
            supplier_id=supplier_id,
        )


def iter_data_files(paths: Iterable[Path]) -> Iterable[Path]:
    for path in paths:
        if path.is_dir():
            yield from sorted(p for p in path.rglob("*") if p.is_file())
        elif path.is_file():
            yield path
