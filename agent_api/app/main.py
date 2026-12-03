from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from .config import Settings, get_settings
from .routes import admin, audit, chat, health, reports, ui, uploads
from .services import AppContext, build_context

STATIC_DIR = Path(__file__).with_name("static")


def create_app(settings: Settings | None = None, context: AppContext | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if getattr(app.state, "context", None) is None:
            app.state.context = build_context(settings)
        try:
            yield
        finally:
            await app.state.context.aclose()

    app = FastAPI(
        title="Bid Box Agent API",
        version="0.1.0",
        description=(
            "OpenAI-compatible facade for the Bid Box procurement intelligence agent. "
            "Advisory findings only; the system never awards a tender."
        ),
        lifespan=lifespan,
    )
    if context is not None:
        app.state.context = context
    elif settings is not None:
        app.state.context = build_context(settings)

    app.include_router(health.router)
    app.include_router(chat.router)
    app.include_router(uploads.router)
    app.include_router(audit.router)
    app.include_router(reports.router)
    app.include_router(admin.router)
    app.include_router(ui.router)

    @app.get("/", include_in_schema=False)
    async def root():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/ui", include_in_schema=False)
    async def ui_page():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/info")
    async def info():
        configured = settings or get_settings()
        return {
            "name": "Bid Box Agent API",
            "model": configured.model_name,
            "chat_model": configured.chat_model,
            "embedding_model": configured.embedding_model,
            "advisory_only": True,
            "message": "Findings for officer review. The system never awards a tender.",
        }

    return app


app = create_app()
