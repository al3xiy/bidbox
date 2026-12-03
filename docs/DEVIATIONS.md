# Deviations and known gaps

Recorded whenever the implementation or the environment differs from the blueprint.

## 2026-12-03 — Regulation source and version

The Kenya Law site (`new.kenyalaw.org` / `kenyalaw.org`) returned an AWS WAF challenge
(HTTP 202 with an empty body) to non-browser clients, so the PDFs could not be fetched
from the primary source automatically.

Substituted official Government mirrors:

- **Public Procurement and Asset Disposal Act, No. 33 of 2015, Revised Edition 2022** —
  from `procurement.gau.ac.ke`, a copy of the National Council for Law Reporting revised
  edition.
- **Public Procurement and Asset Disposal Regulations, Legal Notice 69 of 2020** — from
  `treasury.go.ke` (National Treasury).

The Regulations file is the 2020 Legal Notice as published, not the 31 December 2022
Kenya Law revision. The 2020 Legal Notice is the operative implementing instrument for
the synthetic tender; the 2022 revision was not obtainable automatically. Replace it with
the Kenya Law 2022 revision if a browser-accessible copy is supplied. `scripts/fetch_regulations.py`
records the exact URLs and retrieval date in `data/regulations/README.md`.

The PDFs are deliberately gitignored. A fresh clone must run the fetch script or be given
the official files; no substitute legal text is committed.

## 2026-12-03 — Optional two-service demo mode

To make local demos simple, `deployment/compose.demo.yml` runs only Ollama and the Agent
API. It deliberately omits Traefik, LibreChat, MongoDB, LiteLLM, the ChromaDB server and
SearXNG:

- The Agent API serves its own browser UI at `/`.
- It calls Ollama's OpenAI-compatible `/v1` endpoint directly instead of going through
  LiteLLM.
- It uses an embedded persistent ChromaDB (`BIDBOX_CHROMA_PATH`) instead of a Chroma
  server.
- It uses deterministic hash embeddings so seeding the regulation corpus is instant on
  CPU; the full stack uses `nomic-embed-text` through Ollama.
- Web lookup is disabled in demo mode.
- `BIDBOX_DEMO_FAST=true` pre-extracts the synthetic requirements from the ground-truth
  file for tender `T-001` only and applies deterministic evidence rules there. Uploaded
  tenders use the model for extraction and judgement. This keeps the synthetic walkthrough
  responsive while real uploads exercise the full model path.
- The UI keeps conversation history in browser `localStorage`; the server itself remains
  stateless. Upload endpoints under `/ui/api/*` are unauthenticated and localhost-only.

The full stack remains in `deployment/docker-compose.yml` for the blueprint architecture.
The built-in UI's `/ui/api/*` routes are unauthenticated and intended for localhost only.

## 2026-12-03 — vLLM not used

The blueprint specifies Ollama, and the target host is CPU-only ARM. vLLM is primarily a
GPU inference server, so it was not used. The Agent API only requires an OpenAI-compatible
base URL; on a GPU host, point `BIDBOX_LITELLM_BASE_URL` at vLLM's OpenAI server and set
`BIDBOX_CHAT_MODEL` to the served model. An embedding endpoint is still required (Ollama
or another local embedding server). No cloud APIs are involved.

## 2026-12-03 — Host and model measurements

Development and testing ran on an x86_64 Linux host with 4 CPUs and 7.1 GB RAM, not the
target Oracle ARM VM. Consequently:

- Tokens per second, model load time, peak memory and 3B-vs-7B/Q4-vs-Q8 comparisons have
  **not** been measured yet. `docs/PERFORMANCE.md` says so explicitly rather than
  reporting invented numbers.
- The full stack was not started on this host. Compose configuration was validated with
  `docker compose config`, and every referenced image was checked to publish an `arm64`
  manifest.
- The automated test suite uses a deterministic model test double and the hash embedder.

These measurements must be run on the target host with `scripts/evaluate.py`.

## 2026-12-03 — No LangChain or LlamaIndex

The blueprint's retrieval section suggests LangChain or LlamaIndex for ingestion and
retrieval plumbing. This implementation uses a small, explicit ingestion/chunking module
and a hybrid retriever built directly on SQLite + ChromaDB instead. Reasons: the target
is memory-constrained ARM, the chunking must preserve exact page/section metadata for
citations, and the deterministic pre-checks need raw passage control. The behavior
required by the blueprint (section-aware chunking, hybrid retrieval, rank fusion,
optional re-ranking, separate collections) is implemented and tested; only the framework
choice differs.

## 2026-12-03 — Deterministic workflow orchestration

The blueprint's phase 6 expects the chat sentence "Evaluate suppliers S1 to S3 against
tender T-001" to trigger the full flow. A 3B model may not reliably plan a 45-step tool
sequence, so `app/workflows.py` recognises evaluation/summary/report requests and runs the
same registered tools deterministically, streaming progress. Free-form conversation still
goes through the baseline/Hermes runner. This is a reliability choice, not a guardrail
bypass: every check still goes through the normal tool, schema, evidence and audit paths.

## 2026-12-03 — Deterministic report assembly

The report is assembled in Python from stored findings and stored regulation passages
rather than generated as free prose by the model. This makes guardrails G4 (citations only
from retrieved passages) and G7 (no winner/award language) mechanically enforceable. The
blueprint allows implementation choices and requires the report to use stored findings
only; this is stricter than a model-written report.

## 2026-12-03 — ChromaDB backend and test fallback

ChromaDB is the production vector store (`chromadb/chroma:1.5.9`, arm64 manifest
verified; the Python client is pinned to the same version). Tests use an in-memory vector store so they run without Docker. The Agent API
chooses the backend with `BIDBOX_VECTOR_BACKEND=chroma|memory`. The in-memory backend is
not a production substitute; it is labelled as a development/test fallback.

## 2026-12-03 — Hash embedder fallback

`HashEmbedder` is a deterministic bag-of-words hashing embedder used by tests and for
retrieval-only plumbing checks when Ollama is unavailable. It is not a semantic model and
is never presented as the production embedding model. Production uses
`nomic-embed-text` through LiteLLM. Retrieval numbers measured with the hash embedder are
labelled as such in `docs/EVALUATION.md`.

## 2026-12-03 — Hermes runner parity

`HermesRunner` is implemented against an OpenAI-compatible Hermes chat endpoint that
accepts the same tool schemas and returns tool calls. It shares the tool registry and
audit path. It has **not** been integration-tested against a live Hermes server in this
environment. The baseline runner is the default (`BIDBOX_RUNNER=baseline`) and passes the
end-to-end tests. If Hermes cannot reach parity, the baseline remains the shipped default,
which the blueprint explicitly allows.

## 2026-12-03 — PDF report export

Reports are generated as Markdown and exposed at `/reports/{id}/download`. PDF export is
not implemented. The blueprint says PDF is optional ("if time allows").

## 2026-12-03 — Image tags

The Compose file pins Traefik, Ollama, ChromaDB and MongoDB to specific tags and uses
moving `main-latest`/`latest` tags for LiteLLM, LibreChat and SearXNG. All were checked
for arm64 manifests on 2026-12-03. Pin the moving tags to digests before a long-lived
deployment.

## 2026-12-03 — Basic auth default

`deployment/.env.example` ships a Traefik basic-auth hash for password `change-me`. It is
an example and must be regenerated before deployment with
`htpasswd -nbB admin 'your-password'`.

## 2026-12-03 — Approval identity

LibreChat does not always forward an end-user identity to custom endpoints. The Agent API
uses the OpenAI `user` field when present, otherwise the `X-Officer-Id` header, otherwise
`BIDBOX_OFFICER_ID`. This is recorded in the audit entry as the actor identity.
