from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from .config import Settings
from .db.database import Database
from .schemas import RetrievedPassage

TOKEN_PATTERN = re.compile(r"[a-z0-9]+")
STOPWORDS = {
    "the",
    "a",
    "an",
    "and",
    "or",
    "of",
    "to",
    "in",
    "on",
    "for",
    "by",
    "with",
    "is",
    "are",
    "be",
    "as",
    "at",
    "from",
    "that",
    "this",
    "shall",
    "must",
}


def tokenize(text: str) -> list[str]:
    return [token for token in TOKEN_PATTERN.findall(text.lower()) if token not in STOPWORDS]


def _prefixes(tokens: list[str], length: int = 6) -> set[str]:
    return {token[:length] for token in tokens if len(token) >= length}


@dataclass
class _SparseDoc:
    passage_id: str
    tokens: Counter[str]
    length: int
    document_id: str
    section: str | None
    page: int | None
    text: str
    title: str


class BM25:
    def __init__(self, docs: list[_SparseDoc], k1: float = 1.5, b: float = 0.75):
        self.docs = docs
        self.k1 = k1
        self.b = b
        self.avg_length = (sum(doc.length for doc in docs) / len(docs)) if docs else 0.0
        self.df: Counter[str] = Counter()
        for doc in docs:
            self.df.update(doc.tokens.keys())
        self.n = len(docs)

    def scores(self, query_tokens: list[str]) -> dict[str, float]:
        scores = defaultdict(float)
        for doc in self.docs:
            total = 0.0
            for token in query_tokens:
                tf = doc.tokens.get(token, 0)
                if not tf:
                    continue
                df = self.df.get(token, 0)
                idf = math.log(1 + (self.n - df + 0.5) / (df + 0.5))
                denominator = tf + self.k1 * (
                    1 - self.b + self.b * (doc.length / self.avg_length if self.avg_length else 1)
                )
                total += idf * (tf * (self.k1 + 1)) / denominator
            if total:
                scores[doc.passage_id] = total
        return dict(scores)


class HybridRetriever:
    def __init__(self, db: Database, settings: Settings, vector_store, embedder):
        self.db = db
        self.settings = settings
        self.vector_store = vector_store
        self.embedder = embedder

    def _load_sparse_docs(
        self, collection: str, document_id: str | None = None
    ) -> dict[str, _SparseDoc]:
        sql = """
            SELECT p.id, p.text, p.section, p.page, p.document_id, d.title
            FROM passages p JOIN documents d ON d.id = p.document_id
            WHERE p.collection = ?
        """
        params: list[str] = [collection]
        if document_id:
            sql += " AND p.document_id = ?"
            params.append(document_id)
        rows = self.db.query_all(sql, tuple(params))
        docs: dict[str, _SparseDoc] = {}
        for row in rows:
            tokens = tokenize(row["text"])
            docs[row["id"]] = _SparseDoc(
                passage_id=row["id"],
                tokens=Counter(tokens),
                length=len(tokens),
                document_id=row["document_id"],
                section=row["section"],
                page=row["page"],
                text=row["text"],
                title=row["title"],
            )
        return docs

    async def search(
        self,
        query: str,
        *,
        collection: str = "regulations",
        top_k: int | None = None,
        document_id: str | None = None,
        rerank: bool | None = None,
    ) -> list[RetrievedPassage]:
        top_k = top_k or self.settings.retrieval_top_k
        candidate_k = max(top_k * 4, 20)
        embedding = (await self.embedder.embed([query]))[0]
        dense = await self.vector_store.query(
            collection, embedding, candidate_k, document_id=document_id
        )
        sparse_docs = self._load_sparse_docs(collection, document_id)
        bm25 = BM25(list(sparse_docs.values()))
        sparse_scores = bm25.scores(tokenize(query))
        sparse_ranked = sorted(
            sparse_scores.items(), key=lambda item: item[1], reverse=True
        )[:candidate_k]

        fusion_k = 60
        fused: dict[str, float] = defaultdict(float)
        for rank, record in enumerate(dense):
            fused[record.id] += self.settings.dense_weight / (fusion_k + rank + 1)
        for rank, (passage_id, _score) in enumerate(sparse_ranked):
            fused[passage_id] += self.settings.keyword_weight / (fusion_k + rank + 1)

        use_rerank = self.settings.retrieval_rerank if rerank is None else rerank
        if use_rerank:
            query_prefixes = _prefixes(tokenize(query))
            for doc in sparse_docs.values():
                heading_tokens = tokenize(doc.section or "") + tokenize(doc.title)
                overlap = len(query_prefixes & _prefixes(heading_tokens))
                if overlap:
                    fused[doc.passage_id] += self.settings.section_boost_weight * overlap

        results: list[RetrievedPassage] = []
        for passage_id, score in sorted(fused.items(), key=lambda item: item[1], reverse=True)[
            :top_k
        ]:
            doc = sparse_docs.get(passage_id)
            if doc is None:
                continue
            citation = doc.title
            if doc.section:
                citation = f"{doc.title}, {doc.section}"
            results.append(
                RetrievedPassage(
                    passage_id=passage_id,
                    document_id=doc.document_id,
                    document_title=doc.title,
                    citation=citation,
                    section=doc.section,
                    page=doc.page,
                    text=doc.text,
                    score=round(score, 6),
                    source="local",
                    external=False,
                )
            )
        return results

    async def search_dense_only(
        self, query: str, *, collection: str = "regulations", top_k: int | None = None
    ) -> list[RetrievedPassage]:
        top_k = top_k or self.settings.retrieval_top_k
        embedding = (await self.embedder.embed([query]))[0]
        dense = await self.vector_store.query(collection, embedding, top_k)
        sparse_docs = self._load_sparse_docs(collection)
        results: list[RetrievedPassage] = []
        for record in dense:
            doc = sparse_docs.get(record.id)
            if doc is None:
                continue
            citation = doc.title
            if doc.section:
                citation = f"{doc.title}, {doc.section}"
            results.append(
                RetrievedPassage(
                    passage_id=record.id,
                    document_id=doc.document_id,
                    document_title=doc.title,
                    citation=citation,
                    section=doc.section,
                    page=doc.page,
                    text=doc.text,
                    score=round(record.score, 6),
                )
            )
        return results
