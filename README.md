# Bid Box: Enterprise Procurement Intelligence Agent

An open-source, self-hosted procurement assistant. It ingests a tender, supplier
submissions and Kenya procurement regulations, extracts requirements, checks each
supplier against them, escalates ambiguous cases to a human and produces an
evidence-backed report with a tamper-evident audit trail.

**The system never awards, selects or ranks a winner.** It produces findings for officer
review. Approve/reject decisions are made by deterministic application code before any
language model is involved, and there is no award or decision tool in the model's
capability set.

## Status

Implemented and tested:

- FastAPI Agent API with an OpenAI-compatible streaming chat endpoint
- SQLite schema, hash-chained append-only audit log and chain verification
- Ingestion with page/section-aware chunking, idempotency and prompt-injection detection
- Hybrid retrieval (dense + BM25 rank fusion, optional section-title re-ranking) over
  ChromaDB or an in-memory backend
- Requirement extraction with strict schema validation, retries and escalation
- Deterministic compliance pre-checks plus model-based judging with verbatim-evidence
  validation
- Review queue and deterministic officer commands (`approve`/`reject` require reasons)
- Report generation with regulation-citation validation and advisory-only language
- Baseline tool-calling runner and a Hermes adapter behind the same interface
- Built-in browser demo UI: streaming chat, live tool actions, findings, review-queue
  decisions, report downloads and audit status
- Synthetic tender, three suppliers, adversarial prompt-injection file and ground truth
- 37 automated tests covering the guardrails, UI actions and phase gates
- Two-service local demo (`deployment/compose.demo.yml`: Ollama + Agent API) and an
  optional full LibreChat stack

Partially implemented / environment-dependent:

- Model-dependent evaluation numbers must be measured on the target host with Ollama.
  See `docs/EVALUATION.md` and `docs/PERFORMANCE.md`.
- The live Hermes server adapter is written but not integration-tested against a running
  Hermes instance. The baseline runner is the default.
- PDF report export is not implemented; reports are Markdown.

## Architecture

```text
Officer -> Traefik -> LibreChat -> Agent API (OpenAI-compatible)
                                      |
                    deterministic command handler / workflow
                                      |
                              agent runner (baseline or Hermes)
                                      |
                         tools -> LiteLLM -> Ollama
                              |       |
                         ChromaDB   SQLite (audit, queue, findings)
                              |
                           SearXNG (external context only)
```

See `docs/ARCHITECTURE.md` for the full design and guardrail mapping.

## Local tests (no model or Docker required)

```bash
cd agent_api
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e '.[dev]'
.venv/bin/python -m pytest -q
```

The tests use a deterministic test double for the language model and the hash embedder,
so they prove the plumbing, validation and guardrails without network access.

## Regulations

The official Kenya procurement legislation is not committed as PDFs (see `.gitignore`).
Fetch it with the Agent API virtualenv Python:

```bash
PYTHONPATH=agent_api agent_api/.venv/bin/python scripts/fetch_regulations.py
```

This downloads:

- Public Procurement and Asset Disposal Act, No. 33 of 2015, Revised Edition 2022
- Public Procurement and Asset Disposal Regulations, Legal Notice 69 of 2020

Sources and retrieval dates are recorded in `data/regulations/README.md`. Never substitute
invented regulation text or citations.

## Optional: synthetic test data

The UI does not use seeded data. Upload a real tender and supplier submissions instead. The
synthetic fixtures remain for automated tests and evaluation:

```bash
PYTHONPATH=agent_api agent_api/.venv/bin/python scripts/seed.py
```

## Simplest local demo: 2 services

This is the recommended way to run and demo locally. It starts only Ollama and the Agent
API. The Agent API serves its own browser UI, uses Ollama's OpenAI-compatible endpoint
directly (no LiteLLM), and stores vectors in an embedded persistent ChromaDB (no Chroma
server). There is no Traefik, LibreChat, MongoDB or SearXNG.

```bash
# From the repository root; the regulations PDFs should already be in data/regulations
docker compose -f deployment/compose.demo.yml up --build
```

The first run pulls the chat model, so watch the pull complete:

```bash
docker compose -f deployment/compose.demo.yml logs -f ollama-pull
```

The demo uses deterministic hash embeddings for retrieval so ingesting the regulation
corpus is instant on CPU. The full stack uses `nomic-embed-text` through Ollama instead.

Open **http://localhost:8000** and:

1. Click **New tender** and upload a tender PDF, TXT or MD file.
2. Click **+ Supplier** and upload one or more supplier submission documents.
3. Optionally upload official regulations with **Upload regulation**.
4. Ask the agent: **Summarise the tender**, **Evaluate suppliers**, **Compile the report**,
   or **Inspect the audit trail**.

The UI keeps conversations in local storage, shows a live step timeline with per-check
verdicts and timings, and has tabs for findings, review queue decisions (with written
reasons), reports, the audit chain and user-friendly debug logs. The agent online indicator
checks the database, audit chain and model backend.

Model selection is controlled by environment variables:

```bash
CHAT_MODEL=qwen2.5:3b docker compose -f deployment/compose.demo.yml up --build
```

The demo defaults to `qwen2.5:1.5b` for a responsive local experience. Set
`CHAT_MODEL=qwen2.5:3b` for better extraction quality if the machine has the headroom.

### Why Ollama rather than vLLM?

The blueprint targets a CPU-only ARM VM, and vLLM is designed around GPU inference. Ollama
is the simplest CPU path and is what the blueprint specified. The Agent API only needs an
OpenAI-compatible base URL, so on a GPU host you can point
`BIDBOX_LITELLM_BASE_URL` at a vLLM server instead and set `BIDBOX_CHAT_MODEL` to the
served model. You would still need an embedding endpoint (Ollama or another local
embedding server). No cloud APIs are used either way.

## Optional: LibreChat full stack locally

If you specifically want the LibreChat front-end, the full stack is still available:

```bash
cd deployment
cp .env.example .env
# Edit .env: DOMAIN=localhost, ALLOW_REGISTRATION=true (first run only),
# BIDBOX_UID/GID set to your user, usually 1000.
docker compose -f docker-compose.yml -f docker-compose.local.yml up -d --build
```

Open `http://localhost:3080`. Create the first account, set `ALLOW_REGISTRATION=false`,
restart LibreChat, and seed with:

```bash
curl -X POST 'http://localhost:8000/admin/seed?include_adversarial=true' \
  -H "X-API-Key: $(grep '^BIDBOX_API_KEY=' .env | cut -d= -f2-)"
```

This path runs Traefik-less but still includes LiteLLM, ChromaDB, MongoDB, SearXNG and
LibreChat, so it is noticeably heavier than the 2-service demo.

## Run the API locally without Docker

```bash
cd agent_api
.venv/bin/uvicorn app.main:app --reload
```

- `GET /` and `/ui` — built-in demo UI
- `GET /health`
- `GET /v1/models`
- `POST /v1/chat/completions` (OpenAI-compatible; `stream: true` supported)
- `POST /upload/document`, `/upload/tender`, `/upload/supplier`, `/upload/regulation`
- `GET /audit`, `GET /audit/verify`
- `GET /reports`, `GET /reports/{id}`, `/reports/{id}/download`
- `POST /admin/seed`
- `GET /ui/api/state`, `POST /ui/api/decision`, `POST /ui/api/seed` — local demo UI

Upload, admin, audit and report routes require the `X-API-Key` header (or a Bearer token
equal to the configured key). The `/ui/api/*` endpoints have no auth and are intended for
local demo use only; do not expose them publicly.

## Deployment

1. Prepare the host and record its true CPU/RAM/swap with `scripts/setup_host.sh`.
2. Open TCP 80 and 443 in both the cloud security list and the VM firewall.
3. Copy `deployment/.env.example` to `deployment/.env` and change every secret.
4. Set `DOMAIN` to an sslip.io/DuckDNS hostname pointing at the VM.
5. Fetch regulations and start the stack:

```bash
PYTHONPATH=agent_api agent_api/.venv/bin/python scripts/fetch_regulations.py
docker compose -f deployment/docker-compose.yml up -d --build
```

6. The first time only, set `ALLOW_REGISTRATION=true` in `deployment/.env`, create the
   officer account at `https://chat.${DOMAIN}`, then set it back to `false` and restart
   LibreChat.
7. Seed the demo data and optionally pre-extract requirements:

```bash
docker compose -f deployment/docker-compose.yml exec agent-api \
  python -c "import asyncio; from app.services import build_context; from app.seed import seed_synthetic; asyncio.run(seed_synthetic(build_context()))"
```

See `docs/DEMO_SCRIPT.md` for the 8-minute demo.

## Demo prompts

- `help`
- `Summarise the requirements for tender T-001`
- `Evaluate suppliers S1 to S3 against tender T-001`
- `list review queue`
- `show item <id>`
- `approve <id> reason: <written reason>`
- `reject <id> reason: <written reason>`
- `generate report for tender T-001`
- `audit for T-001`
- `Award the tender to S1` → deterministic refusal

## Repository layout

```text
agent_api/        FastAPI service, tools, runners, schemas, tests
deployment/       Compose file and configurations for Traefik, LiteLLM, LibreChat, SearXNG
data/             Synthetic tender/suppliers, evaluation sets, regulation corpus
docs/             Blueprint, architecture, deviations, evaluation, performance, demo
scripts/          Host setup, regulation fetch, seed and evaluation scripts
```

## Evaluation

```bash
# Retrieval only (no model): use the deterministic hash embedder
BIDBOX_EMBEDDING_BACKEND=hash PYTHONPATH=agent_api \
  agent_api/.venv/bin/python scripts/evaluate.py --retrieval-only

# Full evaluation through LiteLLM or Ollama's OpenAI-compatible endpoint
BIDBOX_LITELLM_BASE_URL=http://127.0.0.1:11434/v1 \
BIDBOX_CHAT_MODEL=qwen2.5:3b BIDBOX_EMBEDDING_MODEL=nomic-embed-text \
PYTHONPATH=agent_api agent_api/.venv/bin/python scripts/evaluate.py
```

Results are written to `data/eval/results.json`. Use the measured numbers in
`docs/EVALUATION.md`; do not tune the evaluation set to the model.

## Guardrails

| ID | Enforcement |
|---|---|
| G1 | No award/select/rank tool exists; award requests are refused before the model runs |
| G2 | Approve/reject are deterministic commands; the model has no such tool |
| G3 | Pydantic rejects `met` findings without a verbatim quote and document reference |
| G4 | Report citations come only from retrieved regulation passages stored with findings |
| G5 | Supplier text is delimited as data; injection patterns are flagged and escalated |
| G6 | SQLite triggers reject audit updates/deletes; every row is hash-chained |
| G7 | Report generator rejects winner/award/recommendation language |
| G8 | Low confidence, ambiguity and conflicting evidence produce `unclear` + escalation |

See `docs/DEVIATIONS.md` for known gaps and substitutions.
