PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('tender', 'supplier', 'regulation', 'other')),
    title TEXT NOT NULL,
    filename TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    tender_id TEXT,
    supplier_id TEXT,
    page_count INTEGER NOT NULL DEFAULT 0,
    injection_flags TEXT NOT NULL DEFAULT '[]',
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tenders (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    document_id TEXT REFERENCES documents(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS suppliers (
    id TEXT PRIMARY KEY,
    tender_id TEXT NOT NULL REFERENCES tenders(id),
    label TEXT NOT NULL,
    name TEXT NOT NULL,
    registration_no TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (tender_id, label)
);

CREATE TABLE IF NOT EXISTS passages (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    collection TEXT NOT NULL,
    text TEXT NOT NULL,
    page INTEGER,
    section TEXT,
    chunk_index INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_passages_collection ON passages(collection);
CREATE INDEX IF NOT EXISTS idx_passages_document ON passages(document_id);

CREATE TABLE IF NOT EXISTS requirements (
    id TEXT PRIMARY KEY,
    tender_id TEXT NOT NULL REFERENCES tenders(id),
    req_id TEXT NOT NULL,
    text TEXT NOT NULL,
    category TEXT NOT NULL,
    mandatory INTEGER NOT NULL DEFAULT 1,
    evidence_needed TEXT NOT NULL DEFAULT '',
    source_page INTEGER,
    source_section TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (tender_id, req_id)
);

CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    tender_id TEXT NOT NULL REFERENCES tenders(id),
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    summary TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS findings (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(id),
    tender_id TEXT NOT NULL REFERENCES tenders(id),
    supplier_id TEXT NOT NULL REFERENCES suppliers(id),
    requirement_id TEXT NOT NULL REFERENCES requirements(id),
    verdict TEXT NOT NULL CHECK (verdict IN ('met', 'missing', 'unclear')),
    evidence_quote TEXT NOT NULL DEFAULT '',
    document_ref TEXT NOT NULL DEFAULT '',
    page INTEGER,
    confidence REAL NOT NULL,
    searched_statement TEXT NOT NULL DEFAULT '',
    rationale TEXT NOT NULL DEFAULT '',
    injection_suspected INTEGER NOT NULL DEFAULT 0,
    judgement_mode TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (run_id, supplier_id, requirement_id)
);

CREATE TABLE IF NOT EXISTS finding_regulations (
    finding_id TEXT NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    passage_id TEXT NOT NULL,
    citation TEXT NOT NULL,
    section TEXT,
    text TEXT NOT NULL,
    score REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (finding_id, passage_id)
);

CREATE TABLE IF NOT EXISTS review_queue (
    id TEXT PRIMARY KEY,
    tender_id TEXT NOT NULL REFERENCES tenders(id),
    supplier_id TEXT REFERENCES suppliers(id),
    requirement_id TEXT REFERENCES requirements(id),
    finding_id TEXT REFERENCES findings(id),
    reason TEXT NOT NULL,
    evidence TEXT NOT NULL DEFAULT '',
    regulation_refs TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'approved', 'rejected')),
    decision TEXT,
    decision_reason TEXT,
    decided_by TEXT,
    decided_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_review_status ON review_queue(status);

CREATE TABLE IF NOT EXISTS reports (
    id TEXT PRIMARY KEY,
    tender_id TEXT NOT NULL REFERENCES tenders(id),
    created_at TEXT NOT NULL,
    version TEXT NOT NULL,
    generated_by TEXT NOT NULL,
    markdown TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    file_path TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    actor_type TEXT NOT NULL CHECK (actor_type IN ('officer', 'agent', 'system')),
    actor_id TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL DEFAULT '',
    target_id TEXT NOT NULL DEFAULT '',
    input_summary TEXT NOT NULL DEFAULT '',
    output_summary TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL UNIQUE
);

CREATE TRIGGER IF NOT EXISTS audit_log_no_update
BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only: updates are forbidden');
END;

CREATE TRIGGER IF NOT EXISTS audit_log_no_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only: deletes are forbidden');
END;
