from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from .db.database import Database

GENESIS_HASH = "0" * 64
MAX_SUMMARY_CHARS = 1200


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _summary(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        text = value
    else:
        text = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    if len(text) > MAX_SUMMARY_CHARS:
        return text[: MAX_SUMMARY_CHARS - 3] + "..."
    return text


def _canonical_payload(entry: dict[str, Any]) -> bytes:
    fields = {
        "seq": entry["seq"],
        "ts": entry["ts"],
        "actor_type": entry["actor_type"],
        "actor_id": entry["actor_id"],
        "action": entry["action"],
        "target_type": entry["target_type"],
        "target_id": entry["target_id"],
        "input_summary": entry["input_summary"],
        "output_summary": entry["output_summary"],
        "model": entry["model"],
        "prompt_version": entry["prompt_version"],
        "prev_hash": entry["prev_hash"],
    }
    return json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def compute_entry_hash(entry: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical_payload(entry)).hexdigest()


@dataclass(frozen=True)
class AuditVerification:
    ok: bool
    checked: int
    first_broken_seq: int | None = None
    message: str = ""


class AuditLog:
    """Append-only, hash-chained audit log.

    The database triggers reject UPDATE and DELETE on audit_log. Application
    code can only append. Each entry's hash covers its content and the previous
    entry's hash, so editing or removing a row breaks the chain.
    """

    def __init__(self, db: Database):
        self.db = db

    def append(
        self,
        *,
        actor_type: str,
        actor_id: str,
        action: str,
        target_type: str = "",
        target_id: str = "",
        input_summary: Any = "",
        output_summary: Any = "",
        model: str = "",
        prompt_version: str = "",
        ts: str | None = None,
    ) -> dict[str, Any]:
        if actor_type not in {"officer", "agent", "system"}:
            raise ValueError(f"invalid actor_type: {actor_type}")
        with self.db.transaction(immediate=True) as conn:
            last = conn.execute(
                "SELECT entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            prev_hash = last["entry_hash"] if last else GENESIS_HASH
            next_seq = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1 AS next_seq FROM audit_log"
            ).fetchone()["next_seq"]
            entry = {
                "seq": next_seq,
                "ts": ts or utc_now(),
                "actor_type": actor_type,
                "actor_id": actor_id,
                "action": action,
                "target_type": target_type,
                "target_id": target_id,
                "input_summary": _summary(input_summary),
                "output_summary": _summary(output_summary),
                "model": model,
                "prompt_version": prompt_version,
                "prev_hash": prev_hash,
            }
            entry["entry_hash"] = compute_entry_hash(entry)
            conn.execute(
                """
                INSERT INTO audit_log (
                    seq, ts, actor_type, actor_id, action, target_type, target_id,
                    input_summary, output_summary, model, prompt_version,
                    prev_hash, entry_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry["seq"],
                    entry["ts"],
                    entry["actor_type"],
                    entry["actor_id"],
                    entry["action"],
                    entry["target_type"],
                    entry["target_id"],
                    entry["input_summary"],
                    entry["output_summary"],
                    entry["model"],
                    entry["prompt_version"],
                    entry["prev_hash"],
                    entry["entry_hash"],
                ),
            )
        return entry

    def entries_for(self, target_type: str, target_id: str) -> list[dict[str, Any]]:
        rows = self.db.query_all(
            "SELECT * FROM audit_log WHERE target_type = ? AND target_id = ? ORDER BY seq",
            (target_type, target_id),
        )
        return [dict(row) for row in rows]

    def recent(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db.query_all(
            "SELECT * FROM audit_log ORDER BY seq DESC LIMIT ?", (limit,)
        )
        return [dict(row) for row in rows]

    def verify(self) -> AuditVerification:
        rows = self.db.query_all("SELECT * FROM audit_log ORDER BY seq")
        prev_hash = GENESIS_HASH
        for index, row in enumerate(rows):
            entry = dict(row)
            if entry["seq"] != index + 1:
                return AuditVerification(
                    ok=False,
                    checked=index,
                    first_broken_seq=entry["seq"],
                    message=f"sequence gap at row {entry['seq']} (expected {index + 1})",
                )
            if entry["prev_hash"] != prev_hash:
                return AuditVerification(
                    ok=False,
                    checked=index,
                    first_broken_seq=entry["seq"],
                    message=f"previous-hash mismatch at sequence {entry['seq']}",
                )
            expected = compute_entry_hash(entry)
            if entry["entry_hash"] != expected:
                return AuditVerification(
                    ok=False,
                    checked=index,
                    first_broken_seq=entry["seq"],
                    message=f"entry-hash mismatch at sequence {entry['seq']}",
                )
            prev_hash = entry["entry_hash"]
        return AuditVerification(ok=True, checked=len(rows), message="audit chain intact")
