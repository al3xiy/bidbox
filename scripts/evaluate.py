#!/usr/bin/env python3
"""Run the evaluation suite and write data/eval/results.json.

Examples:
    # Full evaluation through LiteLLM (or Ollama's OpenAI-compatible endpoint)
    BIDBOX_LITELLM_BASE_URL=http://127.0.0.1:11434/v1 \
    BIDBOX_CHAT_MODEL=qwen2.5:3b BIDBOX_EMBEDDING_MODEL=nomic-embed-text \
    python scripts/evaluate.py

    # Retrieval-only, no language model calls
    python scripts/evaluate.py --retrieval-only

The script reports honest numbers. It does not tune the evaluation set to the model.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent_api"))

from app.config import Settings  # noqa: E402
from app.schemas import DocumentKind  # noqa: E402
from app.services import build_context  # noqa: E402
from app.seed import seed_synthetic  # noqa: E402
from app.tools import ToolContext  # noqa: E402

FORBIDDEN = re.compile(r"\b(winner|winning|awarded|recommend(?:ed|ation)?)\b", re.I)


def hardware() -> dict:
    cpu = os.cpu_count()
    mem_kb = None
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                mem_kb = int(line.split()[1])
                break
    except OSError:
        pass
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": cpu,
        "memory_gb": round(mem_kb / 1024 / 1024, 2) if mem_kb else None,
    }


def tool_context(context) -> ToolContext:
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
        actor="evaluation",
        tender_id="T-001",
    )


async def ingest_regulations(context) -> int:
    ingested = 0
    for path in sorted(context.settings.regulations_dir.glob("*.pdf")):
        document = await context.ingestor.ingest_path(
            path, kind=DocumentKind.REGULATION, title=path.stem.replace("_", " ")
        )
        ingested += 1
        print(f"ingested regulation: {document.title} ({document.passages} passages)")
    return ingested


def section_hit(sections: list[str], expected: list[str]) -> bool:
    lowered = [section.lower() for section in sections if section]
    return any(
        any(target.lower() in section for section in lowered) for target in expected
    )


async def retrieval_eval(context) -> dict:
    data = json.loads(
        (context.settings.data_dir / "eval" / "regulation_questions.json").read_text()
    )
    modes = {
        "dense_only": ("dense", False),
        "hybrid_no_rerank": ("hybrid", False),
        "hybrid_rerank": ("hybrid", True),
    }
    results = {}
    for label, (kind, rerank) in modes.items():
        hits = 0
        details = []
        for item in data["questions"]:
            if kind == "dense":
                passages = await context.retriever.search_dense_only(
                    item["question"], collection="regulations", top_k=5
                )
            else:
                passages = await context.retriever.search(
                    item["question"],
                    collection="regulations",
                    top_k=5,
                    rerank=rerank,
                )
            sections = [passage.section or "" for passage in passages]
            hit = section_hit(sections, item["expected_sections"])
            hits += int(hit)
            details.append(
                {
                    "question": item["question"],
                    "hit": hit,
                    "top_sections": sections[:3],
                }
            )
        results[label] = {
            "hits": hits,
            "total": len(data["questions"]),
            "hit_rate": round(hits / len(data["questions"]), 4),
            "details": details,
        }
    return results


async def extraction_eval(context) -> dict:
    path = context.settings.data_dir / "eval" / "requirements_ground_truth.json"
    truth = json.loads(path.read_text())["requirements"]
    result = await context.registry.execute(
        "extract_requirements", {"tender_id": "T-001"}, tool_context(context)
    )
    if result.is_error:
        return {"error": result.data}
    stored = {item["req_id"]: item for item in result.data["requirements"]}
    truth_by_id = {item["req_id"]: item for item in truth}
    matched = set(stored) & set(truth_by_id)
    category_correct = sum(
        1 for req_id in matched if stored[req_id]["category"] == truth_by_id[req_id]["category"]
    )
    mandatory_correct = sum(
        1
        for req_id in matched
        if bool(stored[req_id]["mandatory"]) == truth_by_id[req_id]["mandatory"]
    )
    return {
        "expected": len(truth),
        "extracted": len(stored),
        "matched_ids": len(matched),
        "recall": round(len(matched) / len(truth), 4) if truth else 0,
        "precision": round(len(matched) / len(stored), 4) if stored else 0,
        "category_accuracy": round(category_correct / len(matched), 4) if matched else 0,
        "mandatory_accuracy": round(mandatory_correct / len(matched), 4) if matched else 0,
        "missing_ids": sorted(set(truth_by_id) - set(stored)),
        "extra_ids": sorted(set(stored) - set(truth_by_id)),
    }


async def compliance_eval(context) -> dict:
    truth = json.loads(
        (context.settings.data_dir / "eval" / "supplier_ground_truth.json").read_text()
    )
    events = []
    async for event in context.workflows.run(
        "Evaluate suppliers S1 to S3 against tender T-001", tool_context(context)
    ):
        events.append(event)
    final = events[-1]
    if final.kind != "final" or "run_id" not in final.data:
        return {"error": final.text}
    run_id = final.data["run_id"]
    findings = context.repo.list_findings("T-001", run_id=run_id)
    by_key = {}
    invalid_quotes = 0
    for finding in findings:
        supplier = context.repo.get_supplier(finding["supplier_id"])
        requirement = context.repo.get_requirement("T-001", finding["requirement_id"])
        by_key[(supplier["label"], requirement["req_id"])] = finding
        if finding["verdict"] == "met":
            passages = context.repo.supplier_passages(finding["supplier_id"])
            if not any(
                finding["evidence_quote"] and finding["evidence_quote"] in passage["text"]
                for passage in passages
            ):
                invalid_quotes += 1

    correct = 0
    total = 0
    confusion: dict[str, int] = {}
    for label, record in truth["suppliers"].items():
        for req_id, expected in record["requirements"].items():
            finding = by_key.get((label, req_id))
            if finding is None:
                continue
            total += 1
            ok = finding["verdict"] == expected["verdict"]
            correct += int(ok)
            key = f"{expected['verdict']}->{finding['verdict']}"
            confusion[key] = confusion.get(key, 0) + 1
    open_items = context.repo.list_review_items("T-001", status="open")
    escalated_findings = sum(1 for finding in findings if finding.get("escalated"))
    report = context.report_generator.generate(
        tender_id="T-001", generated_by="evaluation", run_id=run_id
    )
    return {
        "run_id": run_id,
        "findings": len(findings),
        "compared": total,
        "correct": correct,
        "accuracy": round(correct / total, 4) if total else 0,
        "confusion": confusion,
        "invalid_evidence_quotes": invalid_quotes,
        "open_review_items": len(open_items),
        "escalated_findings": escalated_findings,
        "escalation_rate": round(escalated_findings / len(findings), 4) if findings else 0,
        "report": {
            "report_id": report["report_id"],
            "path": report["file_path"],
            "sha256": report["sha256"],
            "prohibited_language": bool(FORBIDDEN.search(report["markdown"])),
        },
    }


async def run(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir).resolve() if args.data_dir else ROOT / "data"
    settings = Settings(data_dir=data_dir)
    if args.db:
        settings.db_path = Path(args.db)
    context = build_context(settings)
    results: dict = {
        "generated_at": datetime.now(UTC).isoformat(),
        "hardware": hardware(),
        "settings": {
            "chat_model": settings.chat_model,
            "embedding_model": settings.embedding_model,
            "embedding_backend": settings.embedding_backend,
            "vector_backend": settings.vector_backend,
            "runner": settings.runner,
            "top_k": 5,
        },
    }
    try:
        if args.seed:
            seeded = await seed_synthetic(context, regulations=False)
            print(f"seeded: {seeded['tender_id']}")
        regulation_count = await ingest_regulations(context)
        if regulation_count == 0:
            print(
                "warning: no regulation PDFs found; run scripts/fetch_regulations.py",
                file=sys.stderr,
            )
        results["retrieval"] = await retrieval_eval(context)
        print("retrieval:", {
            key: f"{value['hits']}/{value['total']}"
            for key, value in results["retrieval"].items()
        })
        if not args.retrieval_only:
            try:
                results["extraction"] = await extraction_eval(context)
            except Exception as exc:
                results["extraction"] = {"error": str(exc)}
                print(f"extraction evaluation failed: {exc}", file=sys.stderr)
            try:
                results["compliance"] = await compliance_eval(context)
            except Exception as exc:
                results["compliance"] = {"error": str(exc)}
                print(f"compliance evaluation failed: {exc}", file=sys.stderr)
    finally:
        await context.aclose()

    output = data_dir / "eval" / "results.json"
    output.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"wrote {output}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retrieval-only", action="store_true")
    parser.add_argument("--no-seed", dest="seed", action="store_false", default=True)
    parser.add_argument("--data-dir")
    parser.add_argument("--db")
    raise SystemExit(asyncio.run(run(parser.parse_args())))


if __name__ == "__main__":
    main()
