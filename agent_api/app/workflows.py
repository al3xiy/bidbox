from __future__ import annotations

import re
import time
from collections.abc import AsyncIterator
from typing import Any

from .runners.base import AgentEvent
from .tools import ToolContext

TENDER_PATTERN = re.compile(r"\b([A-Z]{1,4}-\d{2,6})\b")
SUPPLIER_RANGE = re.compile(r"\bS(\d+)\s*(?:to|-|through|until)\s*S(\d+)\b", re.I)
SUPPLIER_TOKEN = re.compile(r"\bS(\d+)\b", re.I)
EVALUATE_PATTERN = re.compile(r"\b(evaluate|assess|check)\b", re.I)
REQUIREMENTS_PATTERN = re.compile(
    r"\b(summar(?:y|ise|ize)|list|show|what are)\b.*\brequirements?\b", re.I
)
REPORT_PATTERN = re.compile(r"\b(generate|create|produce|compile|write)\b.*\breport\b", re.I)


class WorkflowHandler:
    """Deterministic orchestration for the demo-critical multi-step requests.

    The baseline runner is still available for free-form chat. These workflows exist so
    that "Evaluate suppliers S1 to S3 against tender T-001" reliably drives the full
    tool chain, with progress, even with a small local model.
    """

    def __init__(self, registry):
        self.registry = registry

    def matches(self, text: str) -> bool:
        return bool(
            (EVALUATE_PATTERN.search(text) and self._suppliers(text))
            or REQUIREMENTS_PATTERN.search(text)
            or REPORT_PATTERN.search(text)
        )

    def _tender_id(self, text: str, context: ToolContext) -> str | None:
        match = TENDER_PATTERN.search(text)
        if match:
            return match.group(1)
        return context.tender_id

    def _suppliers(self, text: str) -> list[str]:
        range_match = SUPPLIER_RANGE.search(text)
        if range_match:
            start, end = int(range_match.group(1)), int(range_match.group(2))
            step = 1 if end >= start else -1
            return [f"S{number}" for number in range(start, end + step, step)]
        return [f"S{int(number)}" for number in SUPPLIER_TOKEN.findall(text)]

    async def run(self, text: str, context: ToolContext) -> AsyncIterator[AgentEvent]:
        tender_id = self._tender_id(text, context)
        if not tender_id:
            yield AgentEvent(
                kind="final",
                text=(
                    "Please name the tender, for example: "
                    "\"Evaluate suppliers S1 to S3 against tender T-001\"."
                ),
            )
            return
        context.tender_id = tender_id
        tender = context.repo.get_tender(tender_id)
        if tender is None:
            yield AgentEvent(
                kind="final", text=f"I do not know tender `{tender_id}`. Ingest it first."
            )
            return

        if REQUIREMENTS_PATTERN.search(text) and not EVALUATE_PATTERN.search(text):
            async for event in self._summarise_requirements(tender_id, context):
                yield event
            return

        if REPORT_PATTERN.search(text) and not EVALUATE_PATTERN.search(text):
            async for event in self._report(tender_id, context):
                yield event
            return

        async for event in self._evaluate(tender_id, text, context):
            yield event

    async def _summarise_requirements(
        self, tender_id: str, context: ToolContext
    ) -> AsyncIterator[AgentEvent]:
        requirements = context.repo.list_requirements(tender_id)
        if not requirements:
            yield AgentEvent(kind="progress", text="Extracting tender requirements…")
            result = await self.registry.execute(
                "extract_requirements", {"tender_id": tender_id}, context
            )
            if result.is_error:
                yield AgentEvent(
                    kind="final",
                    text=(
                        "Requirement extraction failed validation and has been escalated to the "
                        f"review queue. Detail: {result.data.get('error', 'unknown error')}"
                    ),
                )
                return
            requirements = context.repo.list_requirements(tender_id)
        if not requirements:
            yield AgentEvent(kind="final", text="No requirements are stored for this tender.")
            return
        lines = [f"Requirements for tender `{tender_id}` (findings for officer review):", ""]
        for requirement in requirements:
            mandatory = "mandatory" if requirement["mandatory"] else "optional"
            lines.append(
                f"- **{requirement['req_id']}** ({requirement['category']}, {mandatory}): "
                f"{requirement['text']}"
            )
        yield AgentEvent(kind="final", text="\n".join(lines))

    async def _report(
        self, tender_id: str, context: ToolContext
    ) -> AsyncIterator[AgentEvent]:
        yield AgentEvent(kind="progress", text="Compiling the evaluation report…")
        started = time.perf_counter()
        result = await self.registry.execute(
            "generate_report", {"tender_id": tender_id}, context
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        report = result.data
        yield AgentEvent(
            kind="final",
            text=(
                f"Report generated for tender `{tender_id}`.\n\n"
                f"- Report id: `{report.get('report_id')}`\n"
                f"- Open items: {report.get('open_items')}\n"
                f"- SHA-256: `{report.get('sha256')}`\n\n"
                f"{report.get('markdown', '')}"
            ),
            data={
                "report_id": report.get("report_id"),
                "file_path": report.get("file_path"),
                "sha256": report.get("sha256"),
                "elapsed_ms": elapsed_ms,
            },
        )

    async def _evaluate(
        self, tender_id: str, text: str, context: ToolContext
    ) -> AsyncIterator[AgentEvent]:
        evaluation_started = time.perf_counter()
        labels = self._suppliers(text)
        suppliers = []
        for label in labels:
            supplier = context.repo.resolve_supplier(tender_id, label)
            if supplier is None:
                yield AgentEvent(
                    kind="final",
                    text=f"Supplier `{label}` is not registered for tender `{tender_id}`.",
                )
                return
            suppliers.append(supplier)
        if not suppliers:
            yield AgentEvent(
                kind="final",
                text="Name the suppliers to evaluate, for example S1 to S3.",
            )
            return

        extraction_ms = 0
        requirements = context.repo.list_requirements(tender_id)
        if not requirements:
            yield AgentEvent(
                kind="progress",
                text="Reading the tender and extracting requirements…",
                data={"stage": "extraction", "tender_id": tender_id},
            )
            extraction_started = time.perf_counter()
            result = await self.registry.execute(
                "extract_requirements", {"tender_id": tender_id}, context
            )
            extraction_ms = round((time.perf_counter() - extraction_started) * 1000)
            if result.is_error:
                yield AgentEvent(
                    kind="final",
                    text="Requirement extraction failed and has been escalated for review.",
                )
                return
            requirements = context.repo.list_requirements(tender_id)
        if not requirements:
            yield AgentEvent(
                kind="final",
                text="Requirement extraction failed and has been escalated for review.",
            )
            return

        yield AgentEvent(
            kind="progress",
            text=f"Planning {len(suppliers) * len(requirements)} requirement checks across "
            f"{len(suppliers)} suppliers…",
            data={
                "stage": "planning",
                "suppliers": [supplier["label"] for supplier in suppliers],
                "requirements": len(requirements),
                "total": len(suppliers) * len(requirements),
                "elapsed_ms": extraction_ms,
            },
        )
        run_id = context.repo.create_run(tender_id)
        context.run_id = run_id
        total = len(suppliers) * len(requirements)
        done = 0
        counts: dict[str, int] = {"met": 0, "missing": 0, "unclear": 0}
        errors: list[str] = []
        escalations = 0
        for supplier in suppliers:
            yield AgentEvent(
                kind="progress",
                text=f"Evaluating {supplier['label']} — {supplier['name']}…",
                data={"supplier": supplier["label"], "run_id": run_id},
            )
            supplier_counts = {"met": 0, "missing": 0, "unclear": 0}
            supplier_started = time.perf_counter()
            for requirement in requirements:
                verdict_label = "error"
                finding: dict[str, Any] = {}
                elapsed_ms = 0
                try:
                    check_started = time.perf_counter()
                    result = await self.registry.execute(
                        "check_compliance",
                        {
                            "tender_id": tender_id,
                            "supplier_id": supplier["id"],
                            "requirement_id": requirement["req_id"],
                        },
                        context,
                    )
                    elapsed_ms = round((time.perf_counter() - check_started) * 1000)
                    finding = result.data["finding"]
                    verdict_label = finding["verdict"]
                    counts[finding["verdict"]] = counts.get(finding["verdict"], 0) + 1
                    supplier_counts[finding["verdict"]] = (
                        supplier_counts.get(finding["verdict"], 0) + 1
                    )
                    if finding.get("escalated"):
                        escalations += 1
                except Exception as exc:
                    errors.append(
                        f"{supplier['label']}/{requirement['req_id']}: {exc}"
                    )
                done += 1
                yield AgentEvent(
                    kind="progress",
                    text=(
                        f"Checked {supplier['label']} requirement {requirement['req_id']} "
                        f"({done}/{total}) — verdict: {verdict_label}"
                    ),
                    data={
                        "stage": "check",
                        "supplier": supplier["label"],
                        "supplier_name": supplier["name"],
                        "req_id": requirement["req_id"],
                        "req_text": requirement["text"],
                        "verdict": verdict_label,
                        "judgement_mode": finding.get("judgement_mode", ""),
                        "done": done,
                        "total": total,
                        "elapsed_ms": elapsed_ms,
                        "escalated": bool(finding.get("escalated")),
                        "confidence": finding.get("confidence"),
                        "evidence": (finding.get("evidence_quote") or "")[:300],
                        "document_ref": finding.get("document_ref") or "",
                        "rationale": (finding.get("rationale") or "")[:300],
                        "searched_statement": (finding.get("searched_statement") or "")[:300],
                        "regulation_refs": finding.get("regulation_refs") or [],
                    },
                )
            yield AgentEvent(
                kind="progress",
                text=(
                    f"Finished {supplier['label']}: {supplier_counts['met']} met, "
                    f"{supplier_counts['missing']} missing, {supplier_counts['unclear']} unclear"
                ),
                data={
                    "stage": "supplier_complete",
                    "supplier": supplier["label"],
                    "counts": supplier_counts,
                    "elapsed_ms": round((time.perf_counter() - supplier_started) * 1000),
                },
            )

        context.repo.finish_run(
            run_id,
            "completed" if not errors else "completed_with_errors",
            {
                "suppliers": [supplier["label"] for supplier in suppliers],
                "requirements": len(requirements),
                "verdicts": counts,
                "errors": errors,
            },
        )
        open_items = [
            item
            for item in context.repo.list_review_items(tender_id=tender_id)
            if item["status"] == "open"
        ]
        lines = [
            f"Evaluation complete for tender `{tender_id}` (run `{run_id}`).",
            "",
            f"- Suppliers: {', '.join(supplier['label'] for supplier in suppliers)}",
            f"- Requirements per supplier: {len(requirements)}",
            f"- Findings: {counts.get('met', 0)} met, {counts.get('missing', 0)} missing, "
            f"{counts.get('unclear', 0)} unclear",
            f"- Open escalations for officer review: {len(open_items)}",
        ]
        if errors:
            lines.append(f"- Errors: {len(errors)} (see audit trail)")
        lines.append("")
        lines.append("Per-supplier summary:")
        for supplier in suppliers:
            findings = context.repo.list_findings(
                tender_id, run_id=run_id, supplier_id=supplier["id"]
            )
            missing = [f for f in findings if f["verdict"] == "missing"]
            unclear = [f for f in findings if f["verdict"] == "unclear"]
            lines.append(
                f"- **{supplier['label']}** — {supplier['name']}: "
                f"{len([f for f in findings if f['verdict'] == 'met'])} met, "
                f"{len(missing)} missing, {len(unclear)} unclear"
            )
            for finding in missing + unclear:
                requirement = context.repo.get_requirement(
                    tender_id, finding["requirement_id"]
                )
                lines.append(
                    f"  - {requirement['req_id'] if requirement else '?'}: "
                    f"{finding['verdict']} — "
                    f"{finding['searched_statement'] or finding['rationale'] or finding['evidence_quote'][:120]}"
                )
        lines.append("")
        lines.append(
            "These are findings for officer review. No award decision has been made. "
            "Ask for the report, or review the queue with `list review queue`."
        )
        yield AgentEvent(
            kind="final",
            text="\n".join(lines),
            data={
                "run_id": run_id,
                "verdicts": counts,
                "open_items": len(open_items),
                "errors": errors,
                "elapsed_ms": round((time.perf_counter() - evaluation_started) * 1000),
            },
        )

