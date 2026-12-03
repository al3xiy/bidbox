from __future__ import annotations

import httpx

from .config import Settings


class SearxngClient:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def search(self, query: str, limit: int = 5) -> list[dict[str, str]]:
        if not self.settings.enable_web_lookup:
            raise RuntimeError("web lookup is disabled")
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(
                f"{self.settings.searxng_url.rstrip('/')}/search",
                params={
                    "q": query,
                    "format": "json",
                    "categories": "general",
                    "language": "en",
                },
            )
            response.raise_for_status()
            data = response.json()
        results = []
        for result in (data.get("results") or [])[:limit]:
            results.append(
                {
                    "title": result.get("title", ""),
                    "url": result.get("url", ""),
                    "snippet": result.get("content", ""),
                    "source": "external",
                }
            )
        return results
