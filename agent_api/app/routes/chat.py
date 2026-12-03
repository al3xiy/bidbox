from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse

from ..runners.base import AgentEvent
from ..tools import ToolContext

router = APIRouter()
TENDER_PATTERN = re.compile(r"\b([A-Z]{1,4}-\d{2,6})\b")


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict):
                if part.get("type") == "text":
                    parts.append(part.get("text", ""))
                elif "text" in part:
                    parts.append(str(part["text"]))
            elif isinstance(part, str):
                parts.append(part)
        return "\n".join(parts)
    return str(content or "")


def _last_user_text(messages: list[dict[str, Any]]) -> str:
    for message in reversed(messages):
        if message.get("role") == "user":
            return _content_text(message.get("content")).strip()
    return ""


def _clean_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned = []
    for message in messages:
        role = message.get("role")
        if role not in {"user", "assistant"}:
            continue
        text = _content_text(message.get("content")).strip()
        if text:
            cleaned.append({"role": role, "content": text})
    return cleaned


@router.post("/v1/chat/completions")
async def chat_completions(request: Request):
    body = await request.json()
    context = request.app.state.context
    settings = context.settings
    messages = body.get("messages") or []
    stream = bool(body.get("stream", False))
    officer = body.get("user") or request.headers.get("x-officer-id") or settings.officer_id
    text = _last_user_text(messages)
    tender_id = None
    match = TENDER_PATTERN.search(text)
    if match:
        tender_id = match.group(1)
    elif not tender_id:
        tenders = context.repo.list_tenders()
        if len(tenders) == 1:
            tender_id = tenders[0]["id"]

    completion_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"
    created = int(time.time())
    model = settings.model_name
    context.audit.append(
        actor_type="officer",
        actor_id=officer,
        action="chat_request",
        target_type="tender",
        target_id=tender_id or "",
        input_summary={"message": text},
        output_summary={},
        model=model,
        prompt_version=settings.prompt_version,
    )

    async def events():
        command = context.commands.handle(text, officer_id=officer, tender_id=tender_id)
        if command.handled:
            yield AgentEvent(kind="final", text=command.message, data=command.data)
            return
        if text and context.workflows.matches(text):
            async for event in context.workflows.run(text, _tool_context(context, officer, tender_id)):
                yield event
            return
        tool_context = _tool_context(context, officer, tender_id)
        async for event in context.runner.run(
            messages=_clean_messages(messages), context=tool_context
        ):
            yield event

    if not stream:
        chunks: list[str] = []
        final_data: dict[str, Any] = {}
        async for event in events():
            if event.text:
                chunks.append(event.text)
            if event.kind == "final":
                final_data = event.data
        content = "\n\n".join(chunk for chunk in chunks if chunk)
        context.audit.append(
            actor_type="agent",
            actor_id=officer,
            action="chat_response",
            target_type="tender",
            target_id=tender_id or "",
            input_summary={"completion_id": completion_id},
            output_summary={"completed": True},
            model=model,
            prompt_version=settings.prompt_version,
        )
        return JSONResponse(
            {
                "id": completion_id,
                "object": "chat.completion",
                "created": created,
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": content},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                "data": final_data,
            }
        )

    async def stream_body():
        def chunk(
            delta: dict[str, Any],
            finish_reason: str | None = None,
            extra: dict[str, Any] | None = None,
        ) -> str:
            payload = {
                "id": completion_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
            }
            if extra:
                payload["bidbox"] = extra
            return f"data: {json.dumps(payload)}\n\n"

        yield chunk({"role": "assistant"})
        async for event in events():
            if event.kind == "progress":
                text_value = f"\n_{event.text}_\n"
            elif event.kind == "tool":
                text_value = f"\n{event.text}\n"
            elif event.kind == "error":
                text_value = f"\n**Error:** {event.text}\n"
            else:
                text_value = event.text
            if text_value:
                yield chunk(
                    {"content": text_value},
                    extra={"kind": event.kind, "text": event.text, "data": event.data},
                )
        yield chunk({}, finish_reason="stop")
        yield "data: [DONE]\n\n"
        context.audit.append(
            actor_type="agent",
            actor_id=officer,
            action="chat_response",
            target_type="tender",
            target_id=tender_id or "",
            input_summary={"completion_id": completion_id},
            output_summary={"completed": True},
            model=model,
            prompt_version=settings.prompt_version,
        )

    return StreamingResponse(
        stream_body(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _tool_context(context, officer: str, tender_id: str | None) -> ToolContext:
    return ToolContext(
        settings=context.settings,
        db=context.db,
        repo=context.repo,
        audit=context.audit,
        ingestor=context.ingestor,
        retriever=context.retriever,
        checker=context.checker,
        report_generator=context.report_generator,
        searxng_client=context.searxng,
        llm=context.llm,
        actor=officer,
        actor_type="officer",
        tender_id=tender_id,
    )


@router.get("/v1/models")
async def models(request: Request):
    settings = request.app.state.context.settings
    return {
        "object": "list",
        "data": [
            {
                "id": settings.model_name,
                "object": "model",
                "created": 0,
                "owned_by": "bid-box",
            }
        ],
    }


@router.get("/v1/models/{model_id}")
async def model_detail(model_id: str, request: Request):
    settings = request.app.state.context.settings
    if model_id != settings.model_name:
        return JSONResponse({"error": {"message": "model not found"}}, status_code=404)
    return {
        "id": settings.model_name,
        "object": "model",
        "created": 0,
        "owned_by": "bid-box",
    }
