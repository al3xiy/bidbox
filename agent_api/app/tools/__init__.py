from . import (
    audit_summary,
    check,
    escalate,
    extract,
    ingest,
    report_tool,
    retrieve,
    web_lookup,
)
from .base import ToolContext, ToolInputError, ToolRegistry, ToolResult

# Guardrail G1/G2: this list is the complete capability set. There is deliberately
# no award, select, rank-as-winner, approve, reject, delete or audit-edit tool.
TOOL_MODULES = (
    ingest,
    extract,
    retrieve,
    web_lookup,
    check,
    escalate,
    report_tool,
    audit_summary,
)


def build_registry() -> ToolRegistry:
    registry = ToolRegistry()
    for module in TOOL_MODULES:
        registry.register(module.TOOL)
    return registry


__all__ = [
    "ToolContext",
    "ToolInputError",
    "ToolRegistry",
    "ToolResult",
    "build_registry",
]
