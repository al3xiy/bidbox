from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from .config import Settings

JSON_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    raw_arguments: str = ""


@dataclass
class ChatResult:
    content: str
    model: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)


class LLMError(RuntimeError):
    pass


class LLMClient(Protocol):
    async def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1200,
        response_format: dict[str, Any] | None = None,
    ) -> ChatResult: ...

    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class LiteLLMClient:
    """OpenAI-compatible client pointed at the LiteLLM gateway."""

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self._client = httpx.AsyncClient(
            base_url=settings.litellm_base_url.rstrip("/"),
            headers={
                "Authorization": f"Bearer {settings.litellm_api_key}",
                "Content-Type": "application/json",
            },
            timeout=settings.request_timeout_seconds,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1200,
        response_format: dict[str, Any] | None = None,
    ) -> ChatResult:
        payload: dict[str, Any] = {
            "model": self.settings.chat_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if response_format:
            payload["response_format"] = response_format
        try:
            response = await self._client.post("/chat/completions", json=payload)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            # Ollama and some OpenAI-compatible servers reject tools or response_format
            # depending on the model. Retry once without the advanced parameters so a
            # simple local demo still gets an answer.
            if not tools and not response_format:
                raise LLMError(f"chat completion failed: {exc}") from exc
            payload.pop("tools", None)
            payload.pop("tool_choice", None)
            payload.pop("response_format", None)
            try:
                response = await self._client.post("/chat/completions", json=payload)
                response.raise_for_status()
            except httpx.HTTPError as retry_exc:
                raise LLMError(f"chat completion failed: {retry_exc}") from retry_exc
        except httpx.HTTPError as exc:
            raise LLMError(f"chat completion failed: {exc}") from exc

        data = response.json()
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        tool_calls: list[ToolCall] = []
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            raw = function.get("arguments") or "{}"
            try:
                arguments = json.loads(raw) if isinstance(raw, str) else dict(raw)
            except json.JSONDecodeError:
                arguments = {}
            tool_calls.append(
                ToolCall(
                    id=call.get("id", ""),
                    name=function.get("name", ""),
                    arguments=arguments,
                    raw_arguments=raw if isinstance(raw, str) else json.dumps(raw),
                )
            )
        return ChatResult(
            content=message.get("content") or "",
            model=data.get("model") or self.settings.chat_model,
            tool_calls=tool_calls,
            usage=data.get("usage") or {},
            raw=data,
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            response = await self._client.post(
                "/embeddings",
                json={"model": self.settings.embedding_model, "input": texts},
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError(f"embedding request failed: {exc}") from exc
        data = response.json()
        vectors = [item["embedding"] for item in sorted(data["data"], key=lambda i: i["index"])]
        return vectors


class HashEmbedder:
    """Deterministic bag-of-words hashing embedder.

    Used by tests and as an explicitly labelled offline fallback. It is not a
    semantic model; production deployments use the Ollama embedding model
    through LiteLLM.
    """

    def __init__(self, dimensions: int = 256):
        self.dimensions = dimensions

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_one(text) for text in texts]

    def embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        tokens = re.findall(r"[a-z0-9]+", text.lower())
        for token in tokens:
            digest = hashlib.sha256(token.encode()).digest()
            index = int.from_bytes(digest[:4], "big") % self.dimensions
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(value * value for value in vector))
        if norm:
            vector = [value / norm for value in vector]
        return vector


class FakeLLM:
    """Scripted client for tests.

    Responses can be ChatResult objects, dicts, or callables receiving the
    messages. Every call is recorded so tests can assert on prompts.
    """

    def __init__(self, responses: list[Any] | None = None, *, embedder: HashEmbedder | None = None):
        self.responses = list(responses or [])
        self.calls: list[dict[str, Any]] = []
        self.embedder = embedder or HashEmbedder()

    def queue(self, *responses: Any) -> None:
        self.responses.extend(responses)

    async def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> ChatResult:
        self.calls.append({"messages": messages, **kwargs})
        if not self.responses:
            raise AssertionError("FakeLLM has no scripted response left")
        response = self.responses.pop(0)
        if callable(response):
            response = response(messages, **kwargs)
        if asyncio.iscoroutine(response):
            response = await response
        if isinstance(response, ChatResult):
            return response
        if isinstance(response, str):
            return ChatResult(content=response, model="fake")
        if isinstance(response, dict):
            return ChatResult(
                content=response.get("content", ""),
                model=response.get("model", "fake"),
                tool_calls=[
                    ToolCall(**call) if isinstance(call, dict) else call
                    for call in response.get("tool_calls", [])
                ],
                usage=response.get("usage", {}),
                raw=response,
            )
        raise TypeError(f"unsupported fake response: {response!r}")

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return await self.embedder.embed(texts)


def extract_json(text: str) -> Any:
    """Best-effort extraction of a JSON value from a model reply."""
    text = text.strip()
    candidates = [text]
    fenced = JSON_FENCE.search(text)
    if fenced:
        candidates.insert(0, fenced.group(1).strip())
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            pass
    raise ValueError("model response did not contain valid JSON")
