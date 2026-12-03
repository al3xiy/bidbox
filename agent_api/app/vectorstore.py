from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Protocol

from .config import Settings


@dataclass
class VectorRecord:
    id: str
    text: str
    metadata: dict[str, Any]
    vector: list[float]
    score: float = 0.0


class VectorStore(Protocol):
    async def upsert(
        self,
        collection: str,
        ids: list[str],
        texts: list[str],
        embeddings: list[list[float]],
        metadatas: list[dict[str, Any]],
    ) -> None: ...

    async def query(
        self,
        collection: str,
        embedding: list[float],
        top_k: int,
        document_id: str | None = None,
    ) -> list[VectorRecord]: ...


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if not norm_a or not norm_b:
        return 0.0
    return dot / (norm_a * norm_b)


class InMemoryVectorStore:
    def __init__(self) -> None:
        self._data: dict[str, dict[str, VectorRecord]] = {}

    async def upsert(
        self,
        collection: str,
        ids: list[str],
        texts: list[str],
        embeddings: list[list[float]],
        metadatas: list[dict[str, Any]],
    ) -> None:
        bucket = self._data.setdefault(collection, {})
        for record_id, text, vector, metadata in zip(ids, texts, embeddings, metadatas, strict=True):
            bucket[record_id] = VectorRecord(record_id, text, metadata, vector)

    async def query(
        self,
        collection: str,
        embedding: list[float],
        top_k: int,
        document_id: str | None = None,
    ) -> list[VectorRecord]:
        bucket = self._data.get(collection, {})
        scored: list[VectorRecord] = []
        for record in bucket.values():
            if document_id and record.metadata.get("document_id") != document_id:
                continue
            scored.append(
                VectorRecord(
                    record.id,
                    record.text,
                    record.metadata,
                    record.vector,
                    _cosine(embedding, record.vector),
                )
            )
        scored.sort(key=lambda r: r.score, reverse=True)
        return scored[:top_k]

    def count(self, collection: str) -> int:
        return len(self._data.get(collection, {}))

    def all(self, collection: str) -> list[VectorRecord]:
        return list(self._data.get(collection, {}).values())


def _chroma_name(collection: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", collection)[:63]


class ChromaVectorStore:
    """ChromaDB backend. Install the `chroma` extra to use it."""

    def __init__(self, settings: Settings):
        try:
            import chromadb
        except ImportError as exc:  # pragma: no cover - depends on install
            raise RuntimeError(
                "chromadb is not installed; install the 'chroma' extra or set "
                "BIDBOX_VECTOR_BACKEND=memory"
            ) from exc
        if settings.chroma_host and not settings.chroma_path:
            self.client = chromadb.HttpClient(
                host=settings.chroma_host, port=settings.chroma_port
            )
        else:
            path = settings.chroma_path or str(settings.data_dir / "chroma")
            self.client = chromadb.PersistentClient(path=path)

    def _collection(self, name: str):
        return self.client.get_or_create_collection(
            name=_chroma_name(name), metadata={"hnsw:space": "cosine"}
        )

    async def upsert(
        self,
        collection: str,
        ids: list[str],
        texts: list[str],
        embeddings: list[list[float]],
        metadatas: list[dict[str, Any]],
    ) -> None:
        self._collection(collection).upsert(
            ids=ids, documents=texts, embeddings=embeddings, metadatas=metadatas
        )

    async def query(
        self,
        collection: str,
        embedding: list[float],
        top_k: int,
        document_id: str | None = None,
    ) -> list[VectorRecord]:
        where = {"document_id": document_id} if document_id else None
        result = self._collection(collection).query(
            query_embeddings=[embedding],
            n_results=top_k,
            where=where,
            include=["documents", "metadatas", "distances"],
        )
        records: list[VectorRecord] = []
        ids = (result.get("ids") or [[]])[0]
        documents = (result.get("documents") or [[]])[0]
        metadatas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        for record_id, text, metadata, distance in zip(
            ids, documents, metadatas, distances, strict=False
        ):
            records.append(
                VectorRecord(
                    id=record_id,
                    text=text or "",
                    metadata=metadata or {},
                    vector=[],
                    score=1.0 - float(distance),
                )
            )
        return records


def build_vector_store(settings: Settings) -> VectorStore:
    if settings.vector_backend == "chroma":
        return ChromaVectorStore(settings)
    return InMemoryVectorStore()
