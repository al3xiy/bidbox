from __future__ import annotations

import hmac

from fastapi import HTTPException, Request


async def require_api_key(request: Request) -> None:
    settings = request.app.state.context.settings
    header = request.headers.get("x-api-key", "")
    authorization = request.headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        header = authorization[7:].strip()
    if not header or not hmac.compare_digest(header, settings.api_key):
        raise HTTPException(status_code=401, detail="invalid or missing API key")
