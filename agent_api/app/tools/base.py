from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError

from ..config import Settings
from ..db.database import Database


@dataclass
class ToolContext:
    settings: Settings
    db: Database
    repo: Any
    audit: Any
    ingestor: Any
    retriever: Any
    checker: Any
    report_generator: Any
    searxng_client: Any
    llm: Any = None
    actor: str = "agent"
    actor_type: str = "agent"
    tender_id: str | None = None
    run_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolResult:
    content: str
    data: dict[str, Any] = field(default_factory=dict)
    is_error: bool = False


ToolHandler = Callable[[BaseModel, ToolContext], Awaitable[ToolResult]]


@dataclass
class Tool:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: ToolHandler


class ToolInputError(ValueError):
    pass


def _audit_args(payload: BaseModel) -> dict[str, Any]:
    """Keep document bodies out of the audit log; reference them by hash instead."""
    data = payload.model_dump(mode="json")
    if isinstance(data.get("text"), str) and data["text"]:
        raw = data["text"].encode("utf-8")
        data["text"] = f"<{len(raw)} bytes sha256={hashlib.sha256(raw).hexdigest()[:16]}>"
    return data


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def schemas(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.input_model.model_json_schema(),
                },
            }
            for tool in self._tools.values()
        ]

    async def execute(self, name: str, arguments: dict[str, Any], context: ToolContext) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            raise ToolInputError(f"unknown tool: {name}")
        try:
            payload = tool.input_model.model_validate(arguments)
        except ValidationError as exc:
            context.audit.append(
                actor_type=context.actor_type,
                actor_id=context.actor,
                action="tool_call",
                target_type="tool",
                target_id=name,
                input_summary={
                    key: ("<redacted text>" if key == "text" else value)
                    for key, value in arguments.items()
                },
                output_summary={"error": str(exc)},
            )
            raise ToolInputError(f"invalid arguments for {name}: {exc}") from exc
        target_id = next(
            (
                str(value)
                for field in ("tender_id", "supplier_id", "filename", "query", "finding_id")
                if (value := getattr(payload, field, None))
            ),
            "",
        )
        try:
            result = await tool.handler(payload, context)
        except Exception as exc:
            context.audit.append(
                actor_type=context.actor_type,
                actor_id=context.actor,
                action="tool_call",
                target_type="tool",
                target_id=name,
                input_summary=_audit_args(payload),
                output_summary={"error": str(exc)},
            )
            raise
        context.audit.append(
            actor_type=context.actor_type,
            actor_id=context.actor,
            action="tool_call",
            target_type="tool",
            target_id=name,
            input_summary=_audit_args(payload),
            output_summary={"target": target_id, "result": result.data or result.content},
            model=getattr(context.settings, "chat_model", ""),
            prompt_version=context.settings.prompt_version,
        )
        return result
