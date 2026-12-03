from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .audit import AuditLog
from .commands import CommandHandler
from .compliance import ComplianceChecker
from .config import Settings, get_settings
from .db.database import Database
from .ingestion import Ingestor
from .llm import HashEmbedder, LiteLLMClient
from .report import ReportGenerator
from .repository import Repository
from .retrieval import HybridRetriever
from .runners import build_runner
from .searxng import SearxngClient
from .tools import build_registry
from .vectorstore import build_vector_store
from .workflows import WorkflowHandler


@dataclass
class AppContext:
    settings: Settings
    db: Database
    repo: Repository
    audit: AuditLog
    llm: Any
    embedder: Any
    vector_store: Any
    ingestor: Ingestor
    retriever: HybridRetriever
    checker: ComplianceChecker
    report_generator: ReportGenerator
    searxng: SearxngClient
    registry: Any
    runner: Any
    commands: CommandHandler
    workflows: WorkflowHandler

    async def aclose(self) -> None:
        close = getattr(self.llm, "aclose", None)
        if close:
            await close()


def build_context(
    settings: Settings | None = None,
    *,
    llm: Any | None = None,
    vector_store: Any | None = None,
) -> AppContext:
    settings = settings or get_settings()
    settings.ensure_directories()
    db = Database(settings.db_path)
    db.initialize()
    repo = Repository(db)
    audit = AuditLog(db)
    llm = llm or LiteLLMClient(settings)
    embedder = HashEmbedder(settings.embedding_dimensions) if settings.embedding_backend == "hash" else llm
    vector_store = vector_store or build_vector_store(settings)
    ingestor = Ingestor(db, settings, vector_store, embedder)
    retriever = HybridRetriever(db, settings, vector_store, embedder)
    checker = ComplianceChecker(
        db=db,
        settings=settings,
        repo=repo,
        retriever=retriever,
        llm=llm,
        audit=audit,
    )
    report_generator = ReportGenerator(
        db=db, settings=settings, repo=repo, audit=audit
    )
    searxng = SearxngClient(settings)
    registry = build_registry()
    runner = build_runner(settings, llm, registry)
    commands = CommandHandler(db=db, settings=settings, repo=repo, audit=audit)
    workflows = WorkflowHandler(registry)
    return AppContext(
        settings=settings,
        db=db,
        repo=repo,
        audit=audit,
        llm=llm,
        embedder=embedder,
        vector_store=vector_store,
        ingestor=ingestor,
        retriever=retriever,
        checker=checker,
        report_generator=report_generator,
        searxng=searxng,
        registry=registry,
        runner=runner,
        commands=commands,
        workflows=workflows,
    )
