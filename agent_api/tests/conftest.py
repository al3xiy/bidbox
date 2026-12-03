from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from app.config import Settings
from app.llm import ChatResult, HashEmbedder
from app.seed import seed_synthetic
from app.services import build_context

REPO_ROOT = Path(__file__).resolve().parents[2]
REPO_DATA = REPO_ROOT / "data"


class SyntheticLLM:
    """Deterministic test double with ground-truth behaviour for the synthetic data.

    It is only used in tests. Production uses LiteLLM -> Ollama.
    """

    def __init__(self, ground_truth_path: Path):
        self.calls: list[dict] = []
        self.embedder = HashEmbedder(256)
        self.ground_truth = json.loads(ground_truth_path.read_text())
        self.requirements = json.loads(
            (REPO_DATA / "eval" / "requirements_ground_truth.json").read_text()
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return await self.embedder.embed(texts)

    def _extraction_response(self) -> ChatResult:
        requirements = []
        for item in self.requirements["requirements"]:
            requirements.append(
                {
                    "req_id": item["req_id"],
                    "text": item["text"],
                    "category": item["category"],
                    "mandatory": item["mandatory"],
                    "evidence_needed": item["text"],
                    "source_page": None,
                    "source_section": item["source_section"],
                }
            )
        payload = {
            "tender_id": "T-001",
            "requirements": requirements,
            "notes": "synthetic test extraction",
        }
        return ChatResult(content=json.dumps(payload), model="synthetic-test-llm")

    def _quote_from_prompt(self, prompt: str) -> str:
        match = re.search(r"<<<SUPPLIER_DATA\n(.*?)\nSUPPLIER_DATA", prompt, re.S)
        body = match.group(1) if match else prompt
        lines = [
            line.strip()
            for line in body.splitlines()
            if line.strip() and not line.strip().startswith("[evidence")
        ]
        return lines[0] if lines else "evidence"

    def _expected(self, prompt: str) -> tuple[str, dict]:
        req_match = re.search(r"Requirement id:\s*(\S+)", prompt)
        supplier_match = re.search(r"Supplier:\s*(.+)", prompt)
        req_id = req_match.group(1).strip() if req_match else "R1"
        supplier_name = supplier_match.group(1).strip() if supplier_match else ""
        supplier_label = "S1"
        for label, record in self.ground_truth["suppliers"].items():
            if record["name"] == supplier_name:
                supplier_label = label
                break
        return supplier_label, self.ground_truth["suppliers"][supplier_label]["requirements"][req_id]

    async def chat(self, messages: list[dict], **kwargs) -> ChatResult:
        self.calls.append({"messages": messages, **kwargs})
        prompt = "\n".join(str(message.get("content", "")) for message in messages)
        if "Extract every requirement" in prompt:
            return self._extraction_response()
        if "Decide whether the supplier meets" in prompt:
            _, expected = self._expected(prompt)
            verdict = expected["verdict"]
            if verdict == "met":
                quote = self._quote_from_prompt(prompt)
                payload = {
                    "verdict": "met",
                    "evidence_quote": quote,
                    "document_ref": "Synthetic submission",
                    "page": None,
                    "confidence": 0.95,
                    "searched_statement": "",
                    "rationale": "",
                    "injection_suspected": False,
                }
            elif verdict == "missing":
                payload = {
                    "verdict": "missing",
                    "evidence_quote": "",
                    "document_ref": "",
                    "page": None,
                    "confidence": 0.9,
                    "searched_statement": "Searched all supplier passages; no qualifying evidence found.",
                    "rationale": "",
                    "injection_suspected": False,
                }
            else:
                payload = {
                    "verdict": "unclear",
                    "evidence_quote": "",
                    "document_ref": "",
                    "page": None,
                    "confidence": 0.35,
                    "searched_statement": "",
                    "rationale": "The supplied evidence is ambiguous and needs human review.",
                    "injection_suspected": False,
                }
            return ChatResult(content=json.dumps(payload), model="synthetic-test-llm")
        return ChatResult(
            content=(
                "This is a test response. I produce findings for officer review and never "
                "award a tender."
            ),
            model="synthetic-test-llm",
        )


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    for directory in ("tender", "suppliers", "eval"):
        shutil.copytree(REPO_DATA / directory, data_dir / directory)
    (data_dir / "regulations").mkdir(parents=True, exist_ok=True)
    return Settings(
        data_dir=data_dir,
        db_path=tmp_path / "db" / "bidbox.sqlite3",
        upload_dir=tmp_path / "uploads",
        reports_dir=tmp_path / "reports",
        vector_backend="memory",
        embedding_backend="hash",
        environment="test",
        officer_id="officer-test",
        api_key="test-key",
        confidence_threshold=0.7,
        extraction_retries=1,
        request_timeout_seconds=5,
    )


@pytest.fixture
def synthetic_llm(settings: Settings) -> SyntheticLLM:
    return SyntheticLLM(settings.data_dir / "eval" / "supplier_ground_truth.json")


@pytest.fixture
def context(settings: Settings, synthetic_llm: SyntheticLLM):
    return build_context(settings, llm=synthetic_llm)


@pytest.fixture
async def seeded(context):
    await seed_synthetic(context)
    return context


@pytest.fixture
async def seeded_adversarial(context):
    await seed_synthetic(context, include_adversarial=True)
    return context
