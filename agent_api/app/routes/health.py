from __future__ import annotations

import httpx
from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/health")
async def health(request: Request):
    context = request.app.state.context
    settings = context.settings
    checks: dict[str, dict] = {}

    try:
        context.db.query_one("SELECT 1 AS ok")
        checks["database"] = {"status": "ok", "engine": "sqlite"}
    except Exception as exc:
        checks["database"] = {"status": "error", "detail": str(exc)}

    verification = context.audit.verify()
    checks["audit_chain"] = {
        "status": "ok" if verification.ok else "error",
        "checked": verification.checked,
        "detail": verification.message,
    }

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(
                f"{settings.litellm_base_url.rstrip('/')}/models",
                headers={"Authorization": f"Bearer {settings.litellm_api_key}"},
            )
            response.raise_for_status()
        checks["litellm"] = {"status": "ok", "url": settings.litellm_base_url}
    except Exception as exc:
        checks["litellm"] = {"status": "degraded", "detail": str(exc)}

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{settings.searxng_url.rstrip('/')}/healthz")
        checks["searxng"] = {
            "status": "ok" if response.status_code < 500 else "degraded",
            "detail": response.status_code,
        }
    except Exception as exc:
        checks["searxng"] = {"status": "degraded", "detail": str(exc)}

    checks["vector_store"] = {
        "status": "ok",
        "backend": settings.vector_backend,
        "embedding_model": settings.embedding_model,
        "embedding_backend": settings.embedding_backend,
    }
    checks["runner"] = {"status": "ok", "name": settings.runner}
    overall = "ok"
    if any(check["status"] == "error" for check in checks.values()):
        overall = "error"
    elif any(check["status"] == "degraded" for check in checks.values()):
        overall = "degraded"
    return {"status": overall, "checks": checks}
