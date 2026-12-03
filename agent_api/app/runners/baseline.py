from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from ..tools import ToolContext
from .base import AgentEvent, BaseToolLoopRunner


class BaselineRunner(BaseToolLoopRunner):
    """Hand-written tool-calling loop through LiteLLM.

    This is the default runner. It always works with any OpenAI-compatible gateway and
    proves the tool layer without depending on an external agent runtime.
    """

    name = "baseline"

    async def run(
        self, *, messages: list[dict[str, Any]], context: ToolContext
    ) -> AsyncIterator[AgentEvent]:
        async for event in self._run_loop(messages, context):
            yield event
