from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from .config import Settings, get_settings
from .routes import admin, audit, chat, health, reports, uploads
from .services import AppContext, build_context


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

    @app.get("/")
    async def root():
        return {
            "name": "Bid Box Agent API",
            "model": (settings or get_settings()).model_name,
            "advisory_only": True,
            "message": "Findings for officer review. The system never awards a tender.",
        }

    return app


app = create_app()
