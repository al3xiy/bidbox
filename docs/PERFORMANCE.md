# Performance

## Measurement host

Measured on the development host, not the target Oracle ARM VM:

- 4 CPUs
- 7.1 GB RAM
- 4 GB swap
- x86_64 Ubuntu 26.04
- Docker 29.10.1

The target host may be 2 cores / 12 GB. Record its real CPU and RAM with
`scripts/setup_host.sh` before drawing conclusions.

## Automated tests

- `pytest -q`: **34 passed in about 10 s** (deterministic test model, hash embedder, in-memory
  vector store).
- No model inference is involved in this number.

## Retrieval-only run

Command:

```bash
BIDBOX_EMBEDDING_BACKEND=hash PYTHONPATH=agent_api \
  agent_api/.venv/bin/python scripts/evaluate.py --retrieval-only
```

Measured with the deterministic hash embedder and the in-memory vector store:

- Wall time: **24.53 s** (fresh database; includes ingestion and 45 retrieval queries)
- Peak RSS: **84 MB**
- Work: ingest 1,355 regulation passages, then 45 retrieval queries (3 modes × 15
  questions).
- Result: dense 11/15, hybrid 13/15, hybrid + section re-rank 15/15.

This is not a model benchmark. The real embedding model through Ollama will change both
speed and retrieval quality.

## Language model / token throughput

**Not measured on this host.** Ollama was not running during development, and the
development machine had only about 1.7 GB RAM available, below the target stack budget.
No tokens-per-second, model-load, or memory figure is claimed here.

To measure on the target host:

```bash
# 1. Start the stack and pull models
docker compose -f deployment/docker-compose.yml up -d ollama ollama-pull litellm

# 2. Watch memory while the model is warm
docker stats --no-stream
free -h

# 3. Measure a direct completion through LiteLLM
time curl -s http://127.0.0.1:4000/v1/chat/completions \
  -H "Authorization: Bearer $LITELLM_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"model":"procurement-chat","messages":[{"role":"user","content":"Reply with one sentence."}],"max_tokens":64}'

# 4. Run the full evaluation and record wall time
time PYTHONPATH=agent_api agent_api/.venv/bin/python scripts/evaluate.py
```

Also record, for the chosen model and quantization:

- tokens/second for a 256-token generation
- time for one requirement check
- time for a full three-supplier run (45 checks)
- peak RSS of Ollama, LiteLLM, Agent API and ChromaDB
- chat-model keep-alive behaviour (`OLLAMA_KEEP_ALIVE=-1` is set in Compose)

## Memory budget to verify on the target

| Component | Planning budget |
|---|---|
| Ollama + 3B Q4_K_M + embedding model | 3–4 GB |
| LibreChat | 0.5–1 GB |
| MongoDB | 0.5–1 GB |
| Agent API | 0.5–1 GB |
| ChromaDB | 0.3–0.5 GB |
| LiteLLM | 0.5–0.8 GB |
| SearXNG | 0.3 GB |
| Traefik + system | 0.5–1 GB |

Create at least 4 GB of swap before pulling models. Add services in phase order and check
memory after each. If usage exceeds roughly 85 percent, remove SearXNG first, then use a
smaller chat model. Do not remove guardrails.

## Image architecture check

On 2026-12-03 the following published an `arm64` manifest:

- `traefik:v3.3`
- `ollama/ollama:latest`
- `ghcr.io/berriai/litellm:main-latest`
- `chromadb/chroma:1.5.9`
- `mongo:7`
- `searxng/searxng:latest`
- `ghcr.io/danny-avila/librechat:latest`
- `python:3.12-slim` (Agent API base)

Re-check tags before a long-lived deployment.
