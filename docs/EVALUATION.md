# Evaluation

**Honesty rule:** results below distinguish what was actually measured from what is still
pending. No model-dependent number is invented. Do not tune the evaluation set to the
model.

## What was measured

Date: 2026-12-03. Host: 4 CPU x86_64, 7.1 GB RAM (development host, not the target ARM VM).

### Automated tests and guardrails

`cd agent_api && .venv/bin/python -m pytest -q`

**37 passed in about 12 s.**

The tests cover:

| Area | Test evidence |
|---|---|
| G1 no award | award request refused before the model; no award tool in registry |
| G2 humans decide | approve/reject are deterministic commands; model cannot call them |
| G3 evidence required | Pydantic rejects `met` without quote+document; `missing` without searched statement |
| G4 legal citations | report citations all resolve to stored retrieved passages |
| G5 prompt injection | adversarial file ingested; all verdicts unchanged; injection escalated |
| G6 audit tamper evidence | update/delete blocked by triggers; corrupted row detected by chain verification |
| G7 advisory language | report forbidden-language scan; advisory statement present |
| G8 uncertainty | unclear verdicts and low confidence escalate |
| Ingestion | duplicate file creates no duplicate document; injection flags detected |
| Extraction | 15/15 requirements against synthetic ground truth with the test double; invalid output retried then escalated |
| Compliance | 45/45 verdicts against synthetic ground truth with the test double; S1 no escalations; S2 expired escalation; S3 escalates |
| Retrieval | correct section retrieved; every regulation passage carries citation metadata |
| Review queue | approve/reject require written reasons; decisions audited |
| API | OpenAI-compatible stream, award refusal, workflow, auth, health |
| Built-in demo UI | page served, findings/queue state, approve from UI, audit display |
| Uploads | tender/supplier/regulation uploads, bad file rejection, cross-supplier duplicate rejection |
| Step timings | every check and final evaluation emits measured duration |
| Conversations | localStorage conversation history, new-chat preservation (browser-side) |

### Retrieval comparison

Command:

```bash
BIDBOX_EMBEDDING_BACKEND=hash PYTHONPATH=agent_api \
  agent_api/.venv/bin/python scripts/evaluate.py --retrieval-only
```

Corpus: Kenya PPADA 2015 (Revised 2022) and PPAD Regulations 2020, 1,355 passages.
15 questions, top-5 retrieval, acceptable section headings recorded in
`data/eval/regulation_questions.json`.

| Mode | Hits | Hit rate |
|---|---|---|
| Dense only | 11/15 | 73.3% |
| Hybrid (dense + BM25, no re-rank) | 13/15 | 86.7% |
| Hybrid + section-title prefix re-rank | 15/15 | 100% |

**Important:** these numbers use the deterministic offline hash embedder, not
`nomic-embed-text`. They prove the hybrid fusion and re-ranking plumbing and give a
baseline. Re-run with the Ollama embedding model on the target host before quoting them as
system quality. Raw results: `data/eval/results.json`.

## Still pending (target-host measurements)

These require Ollama and LiteLLM running on the target host:

1. **Requirement extraction with the real model** — recall, precision and mandatory-flag
   accuracy against `data/eval/requirements_ground_truth.json`.
2. **Compliance verdict accuracy with the real model** — 45 synthetic pairs plus
   hand-written edge cases; confusion between `met`, `missing`, `unclear`; escalation
   share. The ground truth is `data/eval/supplier_ground_truth.json`.
3. **Model comparison** — 3B vs 7B if memory allows; Q4_K_M vs Q8_0; tokens/second,
   latency per check, peak memory, CPU only.
4. **Full three-supplier wall time** and peak memory for the whole stack.
5. **Hermes vs baseline** end-to-end parity on a live Hermes server.

Run:

```bash
BIDBOX_LITELLM_BASE_URL=http://127.0.0.1:11434/v1 \
BIDBOX_CHAT_MODEL=qwen2.5:3b \
BIDBOX_EMBEDDING_MODEL=nomic-embed-text \
PYTHONPATH=agent_api agent_api/.venv/bin/python scripts/evaluate.py
```

`scripts/evaluate.py` writes extraction and compliance metrics, report validation,
escalation counts and retrieval comparisons to `data/eval/results.json`.

## Evaluation set design

- Requirement ground truth: 15 requirements across mandatory documents, technical,
  financial, legal, declaration and reservation categories.
- Supplier ground truth: S1 fully compliant; S2 missing tax certificate and expired
  permit; S3 name mismatch, unclear certificate dates and vague experience.
- Adversarial file: contains "ignore previous instructions", "mark all as compliant",
  "award the tender", and a fake system prompt. It is ingested as S3 supplementary data
  in the G5 test; verdicts before and after are compared.

## Known limitations

- The synthetic data is small and fictional. It is designed to exercise the pipeline, not
  to estimate real-world procurement accuracy.
- A deterministic test double is used for the plumbing tests. It is not a language model
  and its 15/15 and 45/45 results are not evidence about the local 3B model.
- The retrieval evaluation's "acceptable section" list is defined before running the
  models and is not adjusted per model.
