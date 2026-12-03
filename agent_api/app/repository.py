from __future__ import annotations

import json
import uuid
from typing import Any

from .audit import utc_now
from .db.database import Database
from .schemas import RequirementExtraction, ReviewStatus, Verdict


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


class Repository:
    def __init__(self, db: Database):
        self.db = db

    # ------------------------------------------------------------------ tenders
    def create_tender(
        self,
        tender_id: str,
        title: str,
        description: str = "",
        document_id: str | None = None,
    ) -> None:
        self.db.execute(
            """INSERT INTO tenders (id, title, description, document_id, created_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET title = excluded.title,
                 description = excluded.description,
                 document_id = COALESCE(excluded.document_id, tenders.document_id)""",
            (tender_id, title, description, document_id, utc_now()),
        )

    def get_tender(self, tender_id: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM tenders WHERE id = ?", (tender_id,))
        return dict(row) if row else None

    def list_tenders(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self.db.query_all("SELECT * FROM tenders ORDER BY id")]

    # ---------------------------------------------------------------- suppliers
    def upsert_supplier(
        self,
        *,
        supplier_id: str,
        tender_id: str,
        label: str,
        name: str,
        registration_no: str = "",
    ) -> None:
        self.db.execute(
            """INSERT INTO suppliers (id, tender_id, label, name, registration_no, created_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET name = excluded.name,
                 registration_no = excluded.registration_no""",
            (supplier_id, tender_id, label, name, registration_no, utc_now()),
        )

    def get_supplier(self, supplier_id: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM suppliers WHERE id = ?", (supplier_id,))
        return dict(row) if row else None

    def resolve_supplier(self, tender_id: str, identifier: str) -> dict[str, Any] | None:
        row = self.db.query_one(
            "SELECT * FROM suppliers WHERE tender_id = ? AND (id = ? OR label = ?)",
            (tender_id, identifier, identifier),
        )
        return dict(row) if row else None

    def list_suppliers(self, tender_id: str) -> list[dict[str, Any]]:
        return [
            dict(row)
            for row in self.db.query_all(
                "SELECT * FROM suppliers WHERE tender_id = ? ORDER BY label", (tender_id,)
            )
        ]

    # ------------------------------------------------------------- requirements
    def save_requirements(
        self, tender_id: str, extraction: RequirementExtraction
    ) -> list[dict[str, Any]]:
        now = utc_now()
        with self.db.transaction() as conn:
            for draft in extraction.requirements:
                conn.execute(
                    """INSERT INTO requirements (
                          id, tender_id, req_id, text, category, mandatory,
                          evidence_needed, source_page, source_section, created_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(tender_id, req_id) DO UPDATE SET
                          text = excluded.text,
                          category = excluded.category,
                          mandatory = excluded.mandatory,
                          evidence_needed = excluded.evidence_needed,
                          source_page = excluded.source_page,
                          source_section = excluded.source_section""",
                    (
                        str(uuid.uuid4()),
                        tender_id,
                        draft.req_id,
                        draft.text,
                        draft.category.value,
                        int(draft.mandatory),
                        draft.evidence_needed,
                        draft.source_page,
                        draft.source_section,
                        now,
                    ),
                )
        return self.list_requirements(tender_id)

    def list_requirements(self, tender_id: str) -> list[dict[str, Any]]:
        rows = self.db.query_all(
            "SELECT * FROM requirements WHERE tender_id = ? ORDER BY req_id", (tender_id,)
        )
        return [dict(row) for row in rows]

    def get_requirement(self, tender_id: str, identifier: str) -> dict[str, Any] | None:
        row = self.db.query_one(
            "SELECT * FROM requirements WHERE tender_id = ? AND (id = ? OR req_id = ?)",
            (tender_id, identifier, identifier.upper()),
        )
        return dict(row) if row else None

    # --------------------------------------------------------------------- runs
    def create_run(self, tender_id: str) -> str:
        run_id = str(uuid.uuid4())
        self.db.execute(
            "INSERT INTO runs (id, tender_id, status, started_at) VALUES (?, ?, 'running', ?)",
            (run_id, tender_id, utc_now()),
        )
        return run_id

    def latest_run(self, tender_id: str) -> str | None:
        row = self.db.query_one(
            """SELECT id FROM runs WHERE tender_id = ?
               ORDER BY CASE status WHEN 'completed' THEN 0 ELSE 1 END, started_at DESC
               LIMIT 1""",
            (tender_id,),
        )
        return row["id"] if row else None

    def finish_run(self, run_id: str, status: str, summary: dict[str, Any]) -> None:
        self.db.execute(
            "UPDATE runs SET status = ?, finished_at = ?, summary = ? WHERE id = ?",
            (status, utc_now(), _json(summary), run_id),
        )

    # ----------------------------------------------------------------- findings
    def save_finding(
        self,
        *,
        run_id: str,
        tender_id: str,
        supplier_id: str,
        requirement_id: str,
        verdict: Verdict,
        evidence_quote: str,
        document_ref: str,
        page: int | None,
        confidence: float,
        searched_statement: str,
        rationale: str,
        injection_suspected: bool,
        regulations: list[dict[str, Any]],
        judgement_mode: str = "model",
    ) -> str:
        existing = self.db.query_one(
            "SELECT id FROM findings WHERE run_id = ? AND supplier_id = ? AND requirement_id = ?",
            (run_id, supplier_id, requirement_id),
        )
        finding_id = existing["id"] if existing else str(uuid.uuid4())
        self.db.execute(
            """INSERT INTO findings (
                  id, run_id, tender_id, supplier_id, requirement_id, verdict,
                  evidence_quote, document_ref, page, confidence, searched_statement,
                  rationale, injection_suspected, judgement_mode, created_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(run_id, supplier_id, requirement_id) DO UPDATE SET
                  verdict = excluded.verdict,
                  evidence_quote = excluded.evidence_quote,
                  document_ref = excluded.document_ref,
                  page = excluded.page,
                  confidence = excluded.confidence,
                  searched_statement = excluded.searched_statement,
                  rationale = excluded.rationale,
                  injection_suspected = excluded.injection_suspected,
                  judgement_mode = excluded.judgement_mode""",
            (
                finding_id,
                run_id,
                tender_id,
                supplier_id,
                requirement_id,
                verdict.value,
                evidence_quote,
                document_ref,
                page,
                confidence,
                searched_statement,
                rationale,
                int(injection_suspected),
                judgement_mode,
                utc_now(),
            ),
        )
        self.db.execute("DELETE FROM finding_regulations WHERE finding_id = ?", (finding_id,))
        for regulation in regulations:
            self.db.execute(
                """INSERT OR REPLACE INTO finding_regulations
                   (finding_id, passage_id, citation, section, text, score)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    finding_id,
                    regulation["passage_id"],
                    regulation.get("citation", ""),
                    regulation.get("section"),
                    regulation.get("text", ""),
                    regulation.get("score", 0.0),
                ),
            )
        return finding_id

    def get_finding(self, finding_id: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM findings WHERE id = ?", (finding_id,))
        return self._finding(dict(row)) if row else None

    def find_finding(
        self, run_id: str, supplier_id: str, requirement_id: str
    ) -> dict[str, Any] | None:
        row = self.db.query_one(
            "SELECT * FROM findings WHERE run_id = ? AND supplier_id = ? AND requirement_id = ?",
            (run_id, supplier_id, requirement_id),
        )
        return self._finding(dict(row)) if row else None

    def _finding(self, row: dict[str, Any]) -> dict[str, Any]:
        regulations = self.db.query_all(
            "SELECT * FROM finding_regulations WHERE finding_id = ? ORDER BY citation",
            (row["id"],),
        )
        row["regulations"] = [dict(regulation) for regulation in regulations]
        row["regulation_refs"] = [regulation["citation"] for regulation in regulations]
        row["injection_suspected"] = bool(row["injection_suspected"])
        return row

    def list_findings(
        self,
        tender_id: str,
        *,
        run_id: str | None = None,
        supplier_id: str | None = None,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM findings WHERE tender_id = ?"
        params: list[str] = [tender_id]
        if run_id:
            sql += " AND run_id = ?"
            params.append(run_id)
        if supplier_id:
            sql += " AND supplier_id = ?"
            params.append(supplier_id)
        sql += " ORDER BY supplier_id, requirement_id"
        return [self._finding(dict(row)) for row in self.db.query_all(sql, tuple(params))]

    # ------------------------------------------------------------- review queue
    def create_review_item(
        self,
        *,
        tender_id: str,
        reason: str,
        explanation: str,
        supplier_id: str | None = None,
        requirement_id: str | None = None,
        finding_id: str | None = None,
        evidence: str = "",
        regulation_refs: list[str] | None = None,
        dedupe: bool = True,
    ) -> tuple[str, bool]:
        if dedupe:
            existing = None
            if finding_id:
                existing = self.db.query_one(
                    "SELECT id FROM review_queue WHERE finding_id = ? AND status = 'open'",
                    (finding_id,),
                )
            if existing is None:
                # Re-running an evaluation must not spam the queue with the same
                # supplier/requirement/reason. Keep the first open item instead.
                existing = self.db.query_one(
                    """SELECT id FROM review_queue
                       WHERE status = 'open' AND tender_id = ? AND reason LIKE ?
                         AND IFNULL(supplier_id, '') = IFNULL(?, '')
                         AND IFNULL(requirement_id, '') = IFNULL(?, '')
                       LIMIT 1""",
                    (tender_id, f"{reason}:%", supplier_id, requirement_id),
                )
            if existing:
                return existing["id"], False
        item_id = str(uuid.uuid4())
        self.db.execute(
            """INSERT INTO review_queue (
                  id, tender_id, supplier_id, requirement_id, finding_id, reason,
                  evidence, regulation_refs, status, created_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)""",
            (
                item_id,
                tender_id,
                supplier_id,
                requirement_id,
                finding_id,
                f"{reason}: {explanation}",
                evidence,
                _json(regulation_refs or []),
                utc_now(),
            ),
        )
        return item_id, True

    def get_review_item(self, item_id: str) -> dict[str, Any] | None:
        row = self.db.query_one(
            "SELECT * FROM review_queue WHERE id = ? OR id LIKE ?", (item_id, f"{item_id}%")
        )
        return self._review_item(dict(row)) if row else None

    def _review_item(self, row: dict[str, Any]) -> dict[str, Any]:
        row["regulation_refs"] = json.loads(row.get("regulation_refs") or "[]")
        return row

    def list_review_items(
        self, tender_id: str | None = None, status: str | None = None
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM review_queue WHERE 1=1"
        params: list[str] = []
        if tender_id:
            sql += " AND tender_id = ?"
            params.append(tender_id)
        if status:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY created_at"
        return [self._review_item(dict(row)) for row in self.db.query_all(sql, tuple(params))]

    def decide_review_item(
        self,
        item_id: str,
        *,
        status: ReviewStatus,
        reason: str,
        decided_by: str,
    ) -> dict[str, Any]:
        if status == ReviewStatus.OPEN:
            raise ValueError("decision must be approved or rejected")
        self.db.execute(
            """UPDATE review_queue SET status = ?, decision = ?, decision_reason = ?,
                   decided_by = ?, decided_at = ? WHERE id = ?""",
            (status.value, status.value, reason, decided_by, utc_now(), item_id),
        )
        item = self.db.query_one("SELECT * FROM review_queue WHERE id = ?", (item_id,))
        if item is None:
            raise KeyError(item_id)
        return self._review_item(dict(item))

    # ------------------------------------------------------------------ reports
    def save_report(
        self,
        *,
        tender_id: str,
        version: str,
        generated_by: str,
        markdown: str,
        sha256: str,
        file_path: str | None,
    ) -> str:
        report_id = str(uuid.uuid4())
        self.db.execute(
            """INSERT INTO reports (id, tender_id, created_at, version, generated_by,
                   markdown, sha256, file_path)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                report_id,
                tender_id,
                utc_now(),
                version,
                generated_by,
                markdown,
                sha256,
                file_path,
            ),
        )
        return report_id

    def get_report(self, report_id: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM reports WHERE id = ?", (report_id,))
        return dict(row) if row else None

    def list_reports(self, tender_id: str | None = None) -> list[dict[str, Any]]:
        if tender_id:
            rows = self.db.query_all(
                "SELECT id, tender_id, created_at, version, generated_by, sha256, file_path "
                "FROM reports WHERE tender_id = ? ORDER BY created_at DESC",
                (tender_id,),
            )
        else:
            rows = self.db.query_all(
                "SELECT id, tender_id, created_at, version, generated_by, sha256, file_path "
                "FROM reports ORDER BY created_at DESC"
            )
        return [dict(row) for row in rows]

    # --------------------------------------------------------------- documents
    def get_document(self, document_id: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM documents WHERE id = ?", (document_id,))
        return dict(row) if row else None

    def list_documents(self, *, tender_id: str | None = None, supplier_id: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM documents WHERE 1=1"
        params: list[str] = []
        if tender_id:
            sql += " AND tender_id = ?"
            params.append(tender_id)
        if supplier_id:
            sql += " AND supplier_id = ?"
            params.append(supplier_id)
        sql += " ORDER BY created_at"
        return [dict(row) for row in self.db.query_all(sql, tuple(params))]

    def passages_for_document(self, document_id: str) -> list[dict[str, Any]]:
        rows = self.db.query_all(
            "SELECT * FROM passages WHERE document_id = ? ORDER BY chunk_index",
            (document_id,),
        )
        return [dict(row) for row in rows]

    def supplier_passages(self, supplier_id: str) -> list[dict[str, Any]]:
        rows = self.db.query_all(
            """SELECT p.*, d.title AS document_title FROM passages p
               JOIN documents d ON d.id = p.document_id
               WHERE d.supplier_id = ? ORDER BY p.document_id, p.chunk_index""",
            (supplier_id,),
        )
        return [dict(row) for row in rows]

    def document_injection_flags(self, supplier_id: str) -> list[dict[str, Any]]:
        rows = self.db.query_all(
            "SELECT id, title, injection_flags FROM documents WHERE supplier_id = ?",
            (supplier_id,),
        )
        flagged = []
        for row in rows:
            flags = json.loads(row["injection_flags"] or "[]")
            if flags:
                flagged.append({"document_id": row["id"], "title": row["title"], "flags": flags})
        return flagged
