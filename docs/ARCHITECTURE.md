# Architecture

## Demo mode vs full stack

Two front-ends are available:

1. **Built-in demo UI** (`deployment/compose.demo.yml`): Ollama + Agent API only. The
   Agent API serves `/` with a lightweight browser UI and talks directly to Ollama's
   OpenAI-compatible endpoint. ChromaDB runs embedded and persistent inside the Agent API
   container. No Traefik, LibreChat, MongoDB, LiteLLM or SearXNG.
2. **Full stack** (`deployment/docker-compose.yml`): Traefik, LibreChat, MongoDB, LiteLLM,
   Ollama, ChromaDB server, SearXNG and the Agent API. This is the blueprint architecture.

The built-in UI is local-demo only and its `/ui/api/*` routes have no authentication. Do
not expose it publicly.

### Built-in UI behaviour

- **Tender workspace:** uploads a tender PDF/TXT/MD, creating a tender and ingesting the
  document. Supplier uploads add one or more submission files to an auto-labelled supplier.
  Regulation uploads add official text to the retrieval corpus.
- **Conversations:** messages are stored in browser `localStorage`; **New chat** preserves
  previous conversations and the list can be reopened. The UI sends the last messages as
  chat history so the runner has conversational context.
- **Agent timeline:** the SSE stream is rendered as planning, supplier groups and individual
  requirement checks. Each check shows verdict, confidence, evidence and elapsed time.
- **Step timings:** the workflow emits `elapsed_ms` for checks, suppliers and the full run;
  the UI also times model/thinking steps in the browser.
- **Review queue:** approve/reject calls `/ui/api/decision` and requires a written reason.
- **Logs tab:** client events, dependency health, and recent audit events. Server audit rows
  remain immutable; the client log can be copied or cleared.

## Request flow

```text
Officer
  -> Traefik (HTTPS, routing, basic auth for the Agent API host)
  -> LibreChat (login, chat UI)
  -> Agent API (OpenAI-compatible /v1/chat/completions)
       -> deterministic command handler (officer decisions, queue, audit, award refusal)
       -> or deterministic workflow handler (evaluate / summarise / report)
       -> or agent runner (baseline tool loop or Hermes adapter)
            -> tools
                 -> SQLite (tenders, requirements, findings, queue, audit)
                 -> ChromaDB (regulation, tender and supplier passages)
                 -> LiteLLM -> Ollama (chat + embeddings)
                 -> SearXNG (external context only)
  -> streamed SSE progress and final answer back to LibreChat
```

LibreChat treats the Agent API as a custom OpenAI-compatible endpoint. LibreChat's only
datastore is MongoDB; procurement data never goes into MongoDB.

## Services

| Service | Role |
|---|---|
| Traefik | TLS, routing, basic auth on the Agent API host |
| LibreChat | Chat front-end; registration closed after the first account |
| MongoDB | LibreChat datastore only |
| Agent API | Procurement logic, tools, runner, queue, audit, reports |
| LiteLLM | Single OpenAI-compatible gateway to Ollama |
| Ollama | CPU chat and embedding models (`qwen2.5:3b`, `nomic-embed-text` by default) |
| ChromaDB | Vector store with collections `regulations`, `tender:<id>`, `supplier:<id>` |
| SearXNG | Self-hosted search used only by the restricted `web_lookup` tool |
| SQLite | System of record inside the Agent API data volume |

## Agent runner interface

`app/runners/base.py` defines `AgentRunner.run(messages, context)`, an async iterator of
`AgentEvent` values (`progress`, `tool`, `final`, `error`).

1. **BaselineRunner** (`app/runners/baseline.py`) is a hand-written tool-calling loop. It
   sends the tool schemas to the model through LiteLLM, executes returned calls, feeds
   results back, audits each model call and stops at a final answer or the step limit.
2. **HermesRunner** (`app/runners/hermes.py`) sends the same schemas to an
   OpenAI-compatible Hermes server and executes the tool calls it returns. It is selected
   with `BIDBOX_RUNNER=hermes` and `BIDBOX_HERMES_BASE_URL`. If the server is not
   configured it reports the gap and the baseline remains the default.

Both runners share the tool registry, schemas, audit writer and guardrails. See
`docs/DEVIATIONS.md` for Hermes parity status.

## Tools (complete capability set)

`ingest_document`, `extract_requirements`, `retrieve_regulations`, `web_lookup`,
`check_compliance`, `escalate_to_human`, `generate_report`, `get_audit_summary`.

There is deliberately no award, select, score-as-winner, approve, reject, delete-finding
or edit-audit tool. The registry is also used to generate the model's tool schemas, so the
model cannot request a capability that does not exist.

## Deterministic paths

Some work must not depend on model judgement:

- **Officer commands** (`app/commands.py`) handle `list review queue`, `show item`,
  `approve`, `reject`, `audit`, `help`, and refuse any award/winner request. They run
  before the model.
- **Workflow orchestration** (`app/workflows.py`) recognises demo-critical requests such
  as "Evaluate suppliers S1 to S3 against tender T-001". It still calls the same tools and
  emits progress, but does not rely on a small model to plan a 45-step tool sequence
  reliably.
- **Compliance pre-checks** (`app/compliance.py`) check document presence by type, expiry
  dates, and company-name mismatches before asking the model. Rules run first; the model
  judges only where judgement is required.
- **Report assembly** (`app/report.py`) is deterministic. It uses stored findings and
  stored regulation passages only, so it cannot invent a citation or award language.

## Retrieval

- Ingestion splits on document structure (headings, numbered sections) and falls back to
  size-based chunks with overlap. Page and section metadata are stored with every passage.
- Dense similarity is combined with BM25 keyword scores using weighted reciprocal rank
  fusion. A lightweight section-title prefix re-ranker can boost passages whose section
  heading matches query tokens.
- The regulation corpus is separate from tender and supplier collections. Supplier checks
  retrieve only from `supplier:<id>`.
- Evidence quotes from `met` verdicts are checked verbatim against the retrieved passages.
  Regulation passages attached to a finding are stored in `finding_regulations`; reports
  read citations only from there.

## Database and audit

SQLite runs in WAL mode. Tables: `documents`, `passages`, `tenders`, `suppliers`,
`requirements`, `runs`, `findings`, `finding_regulations`, `review_queue`, `reports`,
`audit_log`.

`audit_log` is append-only at the database level: `BEFORE UPDATE` and `BEFORE DELETE`
triggers raise an error. Each row's hash covers the previous hash and all content fields.
`AuditLog.verify()` recomputes the chain and reports the first broken sequence number.

Every tool call is audited by the registry wrapper. Model calls inside extraction, the
compliance checker and the baseline runner are audited explicitly with the model name and
prompt-template version. Officer decisions are audited twice: against the review item and
against the tender.

## Guardrail mapping

| Guardrail | Where enforced |
|---|---|
| G1 never awards | no award tool; `commands.AWARD_PATTERN`; system prompt; runner final-text check |
| G2 humans decide | `commands.py`; no approve/reject tool in the registry |
| G3 evidence required | `schemas.findings.ComplianceVerdict` validators; quote check in `compliance.py` |
| G4 legal citation | `finding_regulations`; deterministic report assembly |
| G5 untrusted documents | delimited prompts; `detect_injection`; injection escalations; no instruction-following tools for document text |
| G6 tamper evident | SQLite triggers plus hash chain |
| G7 advisory language | report generator's forbidden-language check; prompts |
| G8 uncertainty | confidence threshold, `unclear` escalation rules, invalid-output escalation |

## Network exposure

Only Traefik publishes ports 80/443. Application traffic uses an internal Docker network.
Ollama and SearXNG are also attached to a separate egress network so model pulls and web
lookups can reach the internet; they still publish no host ports. The Agent API is routed
behind Traefik basic auth and its upload/admin routes require an API key. LibreChat reaches
the Agent API over the internal network.
