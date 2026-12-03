# Bid Box Agent API

FastAPI service that exposes an OpenAI-compatible endpoint to LibreChat and implements
the procurement intelligence tools, compliance checks, review queue, audit trail and
report generation.

The service is advisory only. It does not contain an award, selection, approve or reject
tool. Approve/reject decisions are handled by deterministic code before any model call.

## Local development

```bash
cd agent_api
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e '.[dev]'
.venv/bin/python -m pytest -q
.venv/bin/uvicorn app.main:app --reload
```

By default the service uses an in-memory vector store and a deterministic hash embedder
for tests. Production uses LiteLLM -> Ollama plus ChromaDB through the environment
variables in `deployment/.env.example`.

## Routes

- `GET /` and `/ui` — built-in lightweight demo UI (local only)
- `GET /ui/api/state`, `POST /ui/api/seed`, `POST /ui/api/decision` — demo UI actions
- `POST /v1/chat/completions` — OpenAI-compatible streaming chat
- `GET /v1/models` — returns the single `procurement-agent` model
- `GET /health` — dependency status
- `POST /upload/document` (and `/upload/tender`, `/upload/supplier`, `/upload/regulation`) — protected by API key
- `GET /audit`, `GET /audit/verify` — protected by API key
- `GET /reports`, `GET /reports/{id}`, `GET /reports/{id}/download` — protected by API key
- `POST /admin/seed` — protected by API key, seeds synthetic demo data

## Officer commands

`help`, `list review queue`, `show item <id>`, `approve <id> reason: ...`,
`reject <id> reason: ...`, `audit for <tender-id>`.
