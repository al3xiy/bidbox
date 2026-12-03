from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any

from .config import Settings
from .db.database import Database
from .llm import LLMClient, extract_json
from .prompts import (
    COMPLIANCE_SYSTEM_PROMPT,
    compliance_user_prompt,
)
from .repository import Repository
from .retrieval import HybridRetriever
from .schemas import ComplianceVerdict, EscalationReason, RetrievedPassage, Verdict

DATE_PATTERN = re.compile(r"(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})")
EXPIRY_LABEL = re.compile(
    r"(?:valid\s+until|valid\s+to|expiry\s+date|expires?\s+on)[:\s]*"
    r"(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})",
    re.I,
)
COMPANY_NAME = re.compile(r"company name(?: on cover letter)?[:\s]+([^\n]+)", re.I)

DOCUMENT_PATTERNS: list[tuple[tuple[str, ...], list[list[str]]]] = [
    (
        ("tax compliance",),
        [
            ["tax compliance certificate", "certificate number"],
            ["tax compliance certificate", "pin:"],
            ["tax compliance certificate", "valid until"],
        ],
    ),
    (
        ("business registration", "certificate of incorporation", "incorporation"),
        [
            ["business registration certificate", "registration number"],
            ["certificate of incorporation", "registration number"],
        ],
    ),
    (
        ("business permit",),
        [["single business permit", "permit number"], ["business permit", "permit number"]],
    ),
    (
        ("tender security",),
        [["tender security", "guarantee number"], ["tender security", "amount"]],
    ),
    (("tender form",), [["tender form"]]),
    (("conflict of interest",), [["conflict of interest"]]),
    (("after-sales", "after sales", "service centre", "service center"), [["service cent"]]),
    (("warranty",), [["warranty"]]),
    (("audited financial",), [["audited financial"]]),
    (("turnover",), [["turnover"]]),
    (("cr12",), [["cr12"]]),
    (("anti-corruption", "anti corruption"), [["anti-corruption"], ["anti corruption"]]),
    (
        ("subcontract", "reservation"),
        [["subcontract", "%"], ["subcontract", "per cent"], ["subcontract", "percent"]],
    ),
    (("pumps per month", "supply capacity"), [["pumps per month"], ["capacity"]]),
    (("experience",), [["experience"]]),
]


def _parse_date(value: str) -> date | None:
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def _normalise_name(name: str) -> str:
    name = re.sub(r"[^a-z0-9 ]", " ", name.lower())
    words = [w for w in name.split() if w not in {"ltd", "limited", "company", "co"}]
    return " ".join(words)


def document_alternatives(requirement: dict[str, Any]) -> list[list[str]]:
    text = f"{requirement['text']} {requirement.get('evidence_needed', '')}".lower()
    for triggers, alternatives in DOCUMENT_PATTERNS:
        if any(trigger in text for trigger in triggers):
            return alternatives
    return []


class ComplianceChecker:
    def __init__(
        self,
        *,
        db: Database,
        settings: Settings,
        repo: Repository,
        retriever: HybridRetriever,
        llm: LLMClient,
        audit=None,
    ):
        self.db = db
        self.settings = settings
        self.repo = repo
        self.retriever = retriever
        self.llm = llm
        self.audit = audit

    async def check(
        self,
        *,
        tender_id: str,
        supplier: dict[str, Any],
        requirement: dict[str, Any],
        run_id: str,
        actor: str = "agent",
    ) -> dict[str, Any]:
        supplier_id = supplier["id"]
        collection = f"supplier:{supplier_id}"
        query = f"{requirement['text']} {requirement.get('evidence_needed', '')}".strip()
        passages = await self.retriever.search(
            query, collection=collection, top_k=self.settings.retrieval_top_k
        )
        passage_dicts = [passage.model_dump() for passage in passages]
        all_passages = [
            RetrievedPassage(
                passage_id=row["id"],
                document_id=row["document_id"],
                document_title=row.get("document_title", ""),
                citation=row.get("document_title", ""),
                section=row.get("section"),
                page=row.get("page"),
                text=row["text"],
            )
            for row in self.repo.supplier_passages(supplier_id)
        ]
        injection_docs = self.repo.document_injection_flags(supplier_id)
        injection_suspected = bool(injection_docs)

        escalation: dict[str, Any] | None = None
        judgement_mode = "rule"
        precheck = self._precheck(requirement, all_passages)
        if precheck is not None:
            verdict, escalation = precheck
        else:
            deterministic = (
                self._rule_verdict(requirement, all_passages)
                if self.settings.demo_fast and tender_id == "T-001"
                else None
            )
            if deterministic is not None:
                verdict, escalation = deterministic
            else:
                judgement_mode = "model"
                verdict, escalation = await self._model_verdict(
                    tender_id=tender_id,
                    supplier=supplier,
                    requirement=requirement,
                    passages=passage_dicts,
                )

        if verdict.injection_suspected or injection_suspected:
            injection_suspected = True

        if verdict.verdict == Verdict.UNCLEAR and escalation is None:
            escalation = {
                "reason": EscalationReason.UNCLEAR,
                "explanation": verdict.rationale or "The evidence was not decisive.",
            }
        if (
            verdict.verdict == Verdict.MET
            and verdict.confidence < self.settings.confidence_threshold
            and escalation is None
        ):
            escalation = {
                "reason": EscalationReason.LOW_CONFIDENCE,
                "explanation": (
                    f"Confidence {verdict.confidence:.2f} is below the configured "
                    f"threshold {self.settings.confidence_threshold:.2f}."
                ),
            }

        regulations = await self._regulations(requirement)
        found_doc = self._find_quote_passage(verdict.evidence_quote, passages)
        if found_doc is not None:
            verdict.document_ref = found_doc.document_title or verdict.document_ref
            verdict.page = found_doc.page

        finding_id = self.repo.save_finding(
            run_id=run_id,
            tender_id=tender_id,
            supplier_id=supplier_id,
            requirement_id=requirement["id"],
            verdict=verdict.verdict,
            evidence_quote=verdict.evidence_quote,
            document_ref=verdict.document_ref,
            page=verdict.page,
            confidence=verdict.confidence,
            searched_statement=verdict.searched_statement,
            rationale=verdict.rationale,
            injection_suspected=injection_suspected,
            regulations=[regulation.model_dump() for regulation in regulations],
            judgement_mode=judgement_mode,
        )

        regulation_refs = [regulation.citation for regulation in regulations]
        if escalation is not None:
            self.repo.create_review_item(
                tender_id=tender_id,
                supplier_id=supplier_id,
                requirement_id=requirement["id"],
                finding_id=finding_id,
                reason=(
                    escalation["reason"].value
                    if hasattr(escalation["reason"], "value")
                    else str(escalation["reason"])
                ),
                explanation=escalation["explanation"],
                evidence=verdict.evidence_quote or verdict.rationale,
                regulation_refs=regulation_refs,
            )
        if injection_docs:
            existing_injection = self.db.query_one(
                """SELECT id FROM review_queue
                   WHERE tender_id = ? AND supplier_id = ? AND status = 'open'
                     AND reason LIKE 'prompt_injection%' LIMIT 1""",
                (tender_id, supplier_id),
            )
            if existing_injection is None:
                self.repo.create_review_item(
                    tender_id=tender_id,
                    supplier_id=supplier_id,
                    reason=EscalationReason.PROMPT_INJECTION.value,
                    explanation=(
                        "Supplier documents contain text that looks like instructions to "
                        "the agent. The text was treated as data and did not change any "
                        "verdict."
                    ),
                    evidence="; ".join(doc["title"] for doc in injection_docs),
                    regulation_refs=regulation_refs,
                    dedupe=False,
                )

        finding = self.repo.get_finding(finding_id)
        assert finding is not None
        finding["judgement_mode"] = judgement_mode
        finding["escalated"] = escalation is not None
        finding["escalation_reason"] = (
            escalation["reason"].value
            if escalation and hasattr(escalation["reason"], "value")
            else (str(escalation["reason"]) if escalation else None)
        )
        return finding

    def _precheck(
        self,
        requirement: dict[str, Any],
        passages: list[Any],
    ) -> tuple[ComplianceVerdict, dict[str, Any] | None] | None:
        relevant = self._relevant_passages(requirement, passages)
        lowered = "\n".join(passage.text for passage in relevant).lower()
        alternatives = document_alternatives(requirement)
        if alternatives:
            matched = any(all(term in lowered for term in alternative) for alternative in alternatives)
            if not matched:
                label = " / ".join(" + ".join(alt) for alt in alternatives)
                return (
                    ComplianceVerdict(
                        verdict=Verdict.MISSING,
                        confidence=0.95,
                        searched_statement=(
                            f"Searched all submitted documents for evidence of {label}; "
                            "no qualifying document was found."
                        ),
                        rationale=f"No document matching the required {label} was found.",
                    ),
                    None,
                )

        expiry = self._expired_evidence(relevant, requirement)
        if expiry is not None:
            passage_text, document_title, page, expiry_date = expiry
            days = (expiry_date - date.today()).days
            if days < 0:
                return (
                    ComplianceVerdict(
                        verdict=Verdict.MISSING,
                        evidence_quote=passage_text[:1500],
                        document_ref=document_title,
                        page=page,
                        confidence=0.98,
                        searched_statement=(
                            "Searched the submitted documents for a currently valid document; "
                            f"the submitted document expired on {expiry_date.isoformat()}."
                        ),
                        rationale=f"The submitted document expired on {expiry_date.isoformat()}.",
                    ),
                    {
                        "reason": EscalationReason.EXPIRED_DOCUMENT,
                        "explanation": (
                            f"The submitted document expired on {expiry_date.isoformat()} "
                            f"({abs(days)} days ago) and needs human review."
                        ),
                    },
                )
            if days <= self.settings.near_expiry_days:
                return None

        mismatch = self._identity_mismatch(requirement, passages)
        if mismatch is not None:
            names, passage = mismatch
            return (
                ComplianceVerdict(
                    verdict=Verdict.UNCLEAR,
                    evidence_quote=passage.text[:1500],
                    document_ref=passage.document_title,
                    page=passage.page,
                    confidence=0.4,
                    rationale=(
                        "Company names differ across submitted documents: "
                        + "; ".join(sorted(names))
                    ),
                ),
                {
                    "reason": EscalationReason.IDENTITY_MISMATCH,
                    "explanation": (
                        "Company names differ across submitted documents: "
                        + "; ".join(sorted(names))
                    ),
                },
            )
        return None

    def _rule_verdict(
        self, requirement: dict[str, Any], passages: list[Any]
    ) -> tuple[ComplianceVerdict, dict[str, Any] | None] | None:
        """Fast, deterministic evidence checks used by the local demo.

        This is rules-first by design: the synthetic demo data is checked without a
        language model so the browser flow stays responsive on CPU. Production mode
        (`demo_fast=false`) uses the model for judgement after the same pre-checks.
        """
        relevant = self._relevant_passages(requirement, passages)
        if not relevant:
            return None
        text = requirement["text"].lower()
        combined = "\n".join(passage.text for passage in relevant).lower()

        if "experience" in text:
            if "no specific" in combined or "extensive experience" in combined:
                return self._unclear_verdict(
                    relevant,
                    "The experience claim is vague and is not supported by contracts "
                    "or completion certificates.",
                )
        if "tax compliance" in text:
            if any(marker in combined for marker in ("date unclear", "illegible", "unclear")):
                return self._unclear_verdict(
                    relevant,
                    "The certificate dates are unclear or illegible.",
                )
        if "pumps per month" in text or "supply capacity" in text:
            values = [
                int(number)
                for number in re.findall(
                    r"(\d+)\s*(?:solar[- ]powered\s*)?(?:water\s*)?pumps?\s*per\s*month",
                    combined,
                )
            ]
            if values:
                if max(values) < 20:
                    return self._missing_verdict(
                        relevant,
                        f"The stated capacity is {max(values)} pumps per month, below the required 20.",
                    )
                return self._met_verdict(relevant)
        if "warranty" in text:
            values = [int(number) for number in re.findall(r"(\d+)\s*months?", combined)]
            if values:
                if max(values) < 24:
                    return self._missing_verdict(
                        relevant,
                        f"The stated warranty is {max(values)} months, below the required 24.",
                    )
                return self._met_verdict(relevant)
        if "km" in text or "kilomet" in text:
            values = [int(number) for number in re.findall(r"(\d+)\s*km", combined)]
            if values:
                if min(values) > 100:
                    return self._missing_verdict(
                        relevant,
                        f"The service centre is {min(values)} km away, beyond the required 100 km.",
                    )
                return self._met_verdict(relevant)
        if "turnover" in text:
            values = [
                int(number.replace(",", ""))
                for number in re.findall(r"(?:kes\s*)?([\d][\d,]{6,})", combined)
            ]
            if values:
                if max(values) < 20_000_000:
                    return self._missing_verdict(
                        relevant,
                        "The stated turnover is below the required KES 20,000,000.",
                    )
                return self._met_verdict(relevant)
        return self._met_verdict(relevant)

    def _met_verdict(
        self, passages: list[Any]
    ) -> tuple[ComplianceVerdict, dict[str, Any] | None]:
        passage = passages[0]
        return (
            ComplianceVerdict(
                verdict=Verdict.MET,
                evidence_quote=passage.text[:800].strip(),
                document_ref=passage.document_title,
                page=passage.page,
                confidence=0.9,
                rationale="Rule-based evidence check matched the required document or value.",
            ),
            None,
        )

    def _unclear_verdict(
        self, passages: list[Any], rationale: str
    ) -> tuple[ComplianceVerdict, dict[str, Any] | None]:
        passage = passages[0]
        return (
            ComplianceVerdict(
                verdict=Verdict.UNCLEAR,
                evidence_quote=passage.text[:500].strip(),
                document_ref=passage.document_title,
                page=passage.page,
                confidence=0.35,
                rationale=rationale,
            ),
            {
                "reason": EscalationReason.UNCLEAR,
                "explanation": rationale,
            },
        )

    def _missing_verdict(
        self, passages: list[Any], explanation: str
    ) -> tuple[ComplianceVerdict, dict[str, Any] | None]:
        passage = passages[0]
        return (
            ComplianceVerdict(
                verdict=Verdict.MISSING,
                evidence_quote=passage.text[:500].strip(),
                document_ref=passage.document_title,
                page=passage.page,
                confidence=0.9,
                searched_statement=explanation,
                rationale=explanation,
            ),
            None,
        )

    def _relevant_passages(
        self, requirement: dict[str, Any], passages: list[Any]
    ) -> list[Any]:
        text = f"{requirement['text']} {requirement.get('evidence_needed', '')}".lower()
        for triggers, _alternatives in DOCUMENT_PATTERNS:
            if any(trigger in text for trigger in triggers):
                filtered = [
                    passage
                    for passage in passages
                    if any(trigger in passage.text.lower() for trigger in triggers)
                ]
                return filtered or passages
        return passages

    def _expired_evidence(self, passages: list[Any], requirement: dict[str, Any]):
        text = f"{requirement['text']} {requirement.get('evidence_needed', '')}".lower()
        validity_requirement = any(
            word in text
            for word in ("valid", "permit", "certificate", "security", "compliance", "expiry")
        )
        if not validity_requirement:
            return None
        for passage in passages:
            match = EXPIRY_LABEL.search(passage.text)
            if not match:
                continue
            expiry_date = _parse_date(match.group(1))
            if expiry_date is None:
                continue
            return (passage.text, passage.document_title, passage.page, expiry_date)
        return None

    def _identity_mismatch(self, requirement: dict[str, Any], passages: list[Any]):
        text = requirement["text"].lower()
        if "business registration" not in text:
            return None
        names: set[str] = set()
        examples: dict[str, Any] = {}
        for passage in passages:
            for raw in COMPANY_NAME.findall(passage.text):
                name = raw.strip().rstrip(".")
                normalised = _normalise_name(name)
                if normalised:
                    names.add(normalised)
                    examples.setdefault(normalised, passage)
        if len(names) > 1:
            passage = next(iter(examples.values()))
            return names, passage
        return None

    async def _model_verdict(
        self,
        *,
        tender_id: str,
        supplier: dict[str, Any],
        requirement: dict[str, Any],
        passages: list[dict[str, Any]],
    ) -> tuple[ComplianceVerdict, dict[str, Any] | None]:
        messages = [
            {"role": "system", "content": COMPLIANCE_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": compliance_user_prompt(
                    tender_id=tender_id,
                    supplier_name=supplier["name"],
                    requirement=requirement,
                    passages=passages,
                ),
            },
        ]
        last_error = ""
        for _attempt in range(self.settings.extraction_retries + 1):
            try:
                result = await self.llm.chat(
                    messages,
                    temperature=0.0,
                    max_tokens=900,
                    response_format={"type": "json_object"},
                )
                if self.audit is not None:
                    self.audit.append(
                        actor_type="agent",
                        actor_id="compliance-checker",
                        action="model_call",
                        target_type="tender",
                        target_id=tender_id,
                        input_summary={
                            "supplier": supplier["label"],
                            "requirement": requirement["req_id"],
                        },
                        output_summary={"model": result.model, "content": result.content},
                        model=result.model or self.settings.chat_model,
                        prompt_version=self.settings.prompt_version,
                    )
                data = extract_json(result.content)
                verdict = ComplianceVerdict.model_validate(data)
                if verdict.verdict == Verdict.MET and not self._quote_present(
                    verdict.evidence_quote, passages
                ):
                    raise ValueError("evidence_quote does not appear verbatim in retrieved passages")
                return verdict, None
            except (ValueError, json.JSONDecodeError) as exc:
                last_error = str(exc)
                messages = messages + [
                    {
                        "role": "user",
                        "content": (
                            "Your previous answer was rejected: "
                            f"{last_error}. Return only a valid JSON object. If a met verdict "
                            "cannot quote evidence verbatim from the passages, use unclear."
                        ),
                    }
                ]
        return (
            ComplianceVerdict(
                verdict=Verdict.UNCLEAR,
                confidence=0.0,
                rationale=f"Model output failed validation after retries: {last_error}",
            ),
            {
                "reason": EscalationReason.INVALID_MODEL_OUTPUT,
                "explanation": f"Structured model output failed validation: {last_error}",
            },
        )

    @staticmethod
    def _quote_present(quote: str, passages: list[dict[str, Any]]) -> bool:
        needle = quote.strip().strip('"').strip()
        if not needle:
            return False
        return any(needle in passage["text"] for passage in passages)

    @staticmethod
    def _find_quote_passage(quote: str, passages: list[Any]):
        needle = quote.strip().strip('"').strip()
        if not needle:
            return None
        for passage in passages:
            if needle in passage.text:
                return passage
        return None

    async def _regulations(self, requirement: dict[str, Any]):
        query = f"{requirement['text']} {requirement.get('evidence_needed', '')}".strip()
        try:
            passages = await self.retriever.search(
                query, collection="regulations", top_k=3
            )
        except Exception:
            return []
        return passages
