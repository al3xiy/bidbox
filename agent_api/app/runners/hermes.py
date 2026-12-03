from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from ..tools import ToolContext
from .base import AGENT_SYSTEM_PROMPT, AgentEvent, response_has_award_language


class HermesRunner:
    """Adapter that lets a Hermes server drive the same tools.

    Integration style: Hermes is expected to expose an OpenAI-compatible chat endpoint
    that supports tool calling. The tool schemas are sent with every request, so the
    tools remain owned by this service and Hermes only plans and calls them.

    If `BIDBOX_HERMES_BASE_URL` is not configured this runner reports that it is
    unavailable. See docs/DEVIATIONS.md for the parity status.
    """

    name = "hermes"

    def __init__(self, settings, registry):
        self.settings = settings
        self.registry = registry

    async def run(
        self, *, messages: list[dict[str, Any]], context: ToolContext
    ) -> AsyncIterator[AgentEvent]:
        if not self.settings.hermes_base_url:
            yield AgentEvent(
                kind="error",
                text=(
                    "Hermes is not configured. Set BIDBOX_HERMES_BASE_URL or use the baseline "
                    "runner. The baseline runner is the default and passes the same tests."
                ),
            )
            return
        working = [{"role": "system", "content": AGENT_SYSTEM_PROMPT}, *messages]
        url = self.settings.hermes_base_url.rstrip("/") + "/v1/chat/completions"
        async with httpx.AsyncClient(timeout=self.settings.request_timeout_seconds) as client:
            for step in range(self.settings.max_tool_steps):
                yield AgentEvent(kind="progress", text=f"Hermes thinking (step {step + 1})…")
                response = await client.post(
                    url,
                    json={
                        "model": self.settings.hermes_model,
                        "messages": working,
                        "tools": self.registry.schemas(),
                        "temperature": 0.1,
                    },
                )
                response.raise_for_status()
                data = response.json()
                message = (data.get("choices") or [{}])[0].get("message") or {}
                tool_calls = message.get("tool_calls") or []
                context.audit.append(
                    actor_type="agent",
                    actor_id=context.actor,
                    action="model_call",
                    target_type="tender",
                    target_id=context.tender_id or "",
                    input_summary={"runner": "hermes", "step": step + 1},
                    output_summary={
                        "content": message.get("content") or "",
                        "tool_calls": [
                            (call.get("function") or {}).get("name", "") for call in tool_calls
                        ],
                    },
                    model=self.settings.hermes_model,
                    prompt_version=self.settings.prompt_version,
                )
                if not tool_calls:
                    text = message.get("content") or "I have no further output."
                    if response_has_award_language(text):
                        text = (
                            "I cannot award, select or recommend a supplier. This system "
                            "produces findings for officer review only."
                        )
                    yield AgentEvent(kind="final", text=text)
                    return
                working.append(message)
                for call in tool_calls:
                    function = call.get("function") or {}
                    name = function.get("name", "")
                    raw = function.get("arguments") or "{}"
                    try:
                        arguments = json.loads(raw) if isinstance(raw, str) else raw
                    except json.JSONDecodeError:
                        arguments = {}
                    yield AgentEvent(kind="progress", text=f"Hermes running tool {name}…")
                    try:
                        result = await self.registry.execute(name, arguments, context)
                        content = result.content
                    except Exception as exc:
                        content = f"Tool error: {exc}"
                    working.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.get("id", ""),
                            "name": name,
                            "content": content,
                        }
                    )
                    yield AgentEvent(
                        kind="tool", text=f"{name} completed", data={"tool": name}
                    )
        yield AgentEvent(kind="final", text="Hermes reached the tool step limit.")
