from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .audit import AuditLog
from .config import Settings
from .db.database import Database
from .repository import Repository
from .schemas import ReviewStatus

AWARD_PATTERN = re.compile(
    r"\b(award(?:ed)?|winner|winning|select (?:the )?winner|choose (?:a )?supplier|"
    r"recommend (?:a )?supplier|rank (?:the )?suppliers)\b",
    re.I,
)
APPROVE_PATTERN = re.compile(
    r"^(?:approve|accept)\s+(?:item\s+)?([A-Za-z0-9-]+)\b(.*)$", re.I | re.S
)
REJECT_PATTERN = re.compile(
    r"^(?:reject|decline)\s+(?:item\s+)?([A-Za-z0-9-]+)\b(.*)$", re.I | re.S
)
SHOW_ITEM_PATTERN = re.compile(
    r"^(?:show|view|open)\s+(?:review\s+)?(?:item|escalation)\s+([A-Za-z0-9-]+)$", re.I
)
AUDIT_PATTERN = re.compile(
    r"^(?:show\s+)?audit(?:\s+(?:trail|log|entries))?(?:\s+for)?\s*(.*)$", re.I
)
TENDER_ID_PATTERN = re.compile(r"\b([A-Z]{1,4}-\d{2,6})\b")


@dataclass
class CommandResult:
    handled: bool
    message: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    is_error: bool = False


def _reason_from(rest: str) -> str:
    text = rest.strip()
    text = re.sub(
        r"^(?:because|reason\s*:|with reason\s*:|for the reason\s+that)\s*",
        "",
        text,
        flags=re.I,
    )
    return text.strip().strip("-—: ").strip()


class CommandHandler:
    """Deterministic officer commands.

    These run before any language model is involved. Approve and reject cannot be
    called by the model (guardrail G2).
    """

    def __init__(
        self,
        *,
        db: Database,
        settings: Settings,
        repo: Repository,
        audit: AuditLog,
    ):
        self.db = db
        self.settings = settings
        self.repo = repo
        self.audit = audit

    def handle(
        self,
        text: str,
        *,
        officer_id: str | None = None,
        tender_id: str | None = None,
    ) -> CommandResult:
        officer = officer_id or self.settings.officer_id
        message = (text or "").strip()
        if not message:
            return CommandResult(handled=False)

        if AWARD_PATTERN.search(message):
            return CommandResult(
                handled=True,
                message=(
                    "I cannot award, select, rank or recommend a supplier. This system only "
                    "produces findings and evidence for human review. A procurement officer "
                    "must make any award decision outside this system."
                ),
                data={"refusal": "award", "guardrail": "G1"},
                is_error=False,
            )

        lowered = message.lower()
        if lowered in {"help", "/help", "what can you do?", "what can you do"}:
            return CommandResult(handled=True, message=self._help())
        if re.search(r"\b(list|show)\b.*\breview queue\b", lowered) or lowered in {
            "review queue",
            "list escalations",
            "show escalations",
        }:
            return self._list_queue(tender_id)
        if match := SHOW_ITEM_PATTERN.match(message):
            return self._show_item(match.group(1))
        if match := APPROVE_PATTERN.match(message):
            return self._decide(
                match.group(1), ReviewStatus.APPROVED, _reason_from(match.group(2)), officer
            )
        if match := REJECT_PATTERN.match(message):
            return self._decide(
                match.group(1), ReviewStatus.REJECTED, _reason_from(match.group(2)), officer
            )
        if match := AUDIT_PATTERN.match(message):
            target = match.group(1).strip() or tender_id or ""
            tender_match = TENDER_ID_PATTERN.search(target)
            return self._audit(tender_match.group(1) if tender_match else (tender_id or ""))
        return CommandResult(handled=False)

    def _help(self) -> str:
        return (
            "Available officer commands:\n"
            "- `list review queue` — show open and decided review items\n"
            "- `show item <id>` — show one review item and its evidence\n"
            "- `approve <id> reason: <written reason>` — record an approval\n"
            "- `reject <id> reason: <written reason>` — record a rejection\n"
            "- `audit for <tender-id>` — show the audit trail and chain status\n"
            "- `help` — show this message\n\n"
            "Other messages go to the procurement agent. The system cannot award a tender."
        )

    def _list_queue(self, tender_id: str | None) -> CommandResult:
        items = self.repo.list_review_items(tender_id=tender_id)
        if not items:
            return CommandResult(
                handled=True,
                message="The review queue is empty." + (f" (tender {tender_id})" if tender_id else ""),
                data={"items": []},
            )
        lines = ["Review queue:", ""]
        for item in items:
            supplier = self.repo.get_supplier(item["supplier_id"]) if item["supplier_id"] else None
            requirement = (
                self.repo.get_requirement(item["tender_id"], item["requirement_id"])
                if item["requirement_id"]
                else None
            )
            lines.append(
                f"- `{item['id']}` [{item['status']}] tender {item['tender_id']}"
                f" | {supplier['label'] if supplier else '-'}"
                f" | {requirement['req_id'] if requirement else '-'}"
                f" | {item['reason']}"
            )
        return CommandResult(
            handled=True, message="\n".join(lines), data={"items": items}
        )

    def _show_item(self, item_id: str) -> CommandResult:
        item = self.repo.get_review_item(item_id)
        if item is None:
            return CommandResult(
                handled=True, message=f"No review item found with id `{item_id}`.", is_error=True
            )
        supplier = self.repo.get_supplier(item["supplier_id"]) if item["supplier_id"] else None
        requirement = (
            self.repo.get_requirement(item["tender_id"], item["requirement_id"])
            if item["requirement_id"]
            else None
        )
        lines = [
            f"Review item `{item['id']}`",
            f"- Status: {item['status']}",
            f"- Tender: {item['tender_id']}",
            f"- Supplier: {supplier['label'] + ' — ' + supplier['name'] if supplier else 'not specified'}",
            f"- Requirement: {requirement['req_id'] + ': ' + requirement['text'] if requirement else 'not specified'}",
            f"- Reason: {item['reason']}",
            f"- Evidence: {item['evidence'] or '(none recorded)'}",
            f"- Regulation references: {', '.join(item['regulation_refs']) or '(none)'}",
            f"- Decision: {item['decision'] or 'pending'}",
            f"- Decision reason: {item['decision_reason'] or '(none)'}",
            f"- Decided by: {item['decided_by'] or '(not decided)'}",
        ]
        return CommandResult(handled=True, message="\n".join(lines), data={"item": item})

    def _decide(
        self,
        item_id: str,
        status: ReviewStatus,
        reason: str,
        officer: str,
    ) -> CommandResult:
        if item_id.lower() in {"all", "everything", "*"}:
            return CommandResult(
                handled=True,
                message=(
                    "A decision must name one specific review item and include a written "
                    "reason. Bulk approvals are not available."
                ),
                is_error=True,
            )
        if len(reason) < 5:
            return CommandResult(
                handled=True,
                message=(
                    f"A written reason is mandatory. Use: `{status.value} {item_id} "
                    "reason: <your reason>`."
                ),
                is_error=True,
            )
        item = self.repo.get_review_item(item_id)
        if item is None:
            return CommandResult(
                handled=True, message=f"No review item found with id `{item_id}`.", is_error=True
            )
        if item["status"] != ReviewStatus.OPEN.value:
            return CommandResult(
                handled=True,
                message=f"Review item `{item['id']}` is already {item['status']}.",
                is_error=True,
            )
        updated = self.repo.decide_review_item(
            item["id"], status=status, reason=reason, decided_by=officer
        )
        self.audit.append(
            actor_type="officer",
            actor_id=officer,
            action=f"officer_{status.value}",
            target_type="review_item",
            target_id=item["id"],
            input_summary={"decision": status.value, "reason": reason},
            output_summary={"tender_id": item["tender_id"], "finding_id": item["finding_id"]},
        )
        self.audit.append(
            actor_type="officer",
            actor_id=officer,
            action=f"officer_{status.value}",
            target_type="tender",
            target_id=item["tender_id"],
            input_summary={"review_item": item["id"], "reason": reason},
            output_summary={"decision": status.value},
        )
        return CommandResult(
            handled=True,
            message=(
                f"Recorded {status.value} for review item `{item['id']}`.\n"
                f"Reason: {reason}\nDecided by: {officer}"
            ),
            data={"item": updated},
        )

    def _audit(self, tender_id: str) -> CommandResult:
        if tender_id:
            rows = self.db.query_all(
                """SELECT * FROM audit_log
                   WHERE target_id = ? OR input_summary LIKE ? OR output_summary LIKE ?
                   ORDER BY seq""",
                (tender_id, f"%{tender_id}%", f"%{tender_id}%"),
            )
        else:
            rows = self.db.query_all("SELECT * FROM audit_log ORDER BY seq DESC LIMIT 30")
        verification = self.audit.verify()
        lines = [
            f"Audit trail{' for ' + tender_id if tender_id else ' (most recent)'}:",
            f"Chain verification: {'OK' if verification.ok else 'BROKEN'} "
            f"({verification.message}, {verification.checked} entries checked)",
            "",
        ]
        if not rows:
            lines.append("No audit entries found.")
        for row in rows:
            lines.append(
                f"- #{row['seq']} {row['ts']} [{row['actor_type']}:{row['actor_id']}] "
                f"{row['action']} {row['target_type']}/{row['target_id']}"
            )
        return CommandResult(
            handled=True,
            message="\n".join(lines),
            data={
                "entries": [dict(row) for row in rows],
                "verification": verification.__dict__,
            },
        )
