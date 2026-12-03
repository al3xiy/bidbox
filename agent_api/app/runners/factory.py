from __future__ import annotations

from ..config import Settings
from ..tools import ToolRegistry
from .baseline import BaselineRunner
from .hermes import HermesRunner


def build_runner(settings: Settings, llm, registry: ToolRegistry):
    if settings.runner == "hermes":
        return HermesRunner(settings, registry)
    return BaselineRunner(llm, registry, settings)
