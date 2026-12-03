# Demo script (target about 8 minutes)

## Pre-demo checklist

- Stack healthy: `GET https://agent.${DOMAIN}/health` returns `status: ok` (or
  `degraded` only for SearXNG if intentionally disabled).
- Models pulled and warm: `docker compose exec ollama ollama list`; send one warm-up
  message before the demo.
- Synthetic data seeded, including the adversarial file for the injection test:
  `POST /admin/seed?include_adversarial=true` with the API key, or run `scripts/seed.py`.
- Requirements pre-extracted so step 3 is fast (run one "Summarise the requirements for
  tender T-001" before the audience arrives).
- A backup screen recording exists for the slow model-dependent steps.
- Have a terminal open with the audit verification and report download URLs ready.

## 1. Public URL and login (0:00–0:45)

Open `https://chat.${DOMAIN}`. Log in as the officer. Say: registration is closed after
the first account.

## 2. Problem and guardrail (0:45–1:15)

"Procurement officers must compare many suppliers against a tender and its regulations.
This assistant extracts requirements, checks evidence, escalates ambiguity and writes an
evidence-backed report. It never awards a tender. There is no award tool in the system;
humans decide."

## 3. Summarise the tender (1:15–1:50)

Send:

```text
Summarise the requirements for tender T-001
```

Show the 15 requirements with categories and mandatory flags.

## 4. Evaluate S1 to S3 (1:50–3:15)

Send:

```text
Evaluate suppliers S1 to S3 against tender T-001
```

Watch live progress: per-supplier and per-requirement updates. At the end show the
summary: S1 clean, S2 missing and expired findings, S3 unclear items.

## 5. S1 and S2 (3:15–4:15)

Ask:

```text
Show the findings for S1 and S2 with the evidence and any regulation citations
```

Point out that every `met` finding has a verbatim quote and document/page reference. S2's
expired permit is a potential violation and is escalated. The report does not name a
winner.

## 6. S3 escalations and officer decisions (4:15–5:30)

Send `list review queue`. Open the S3 items with `show item <id>`. Approve one with a
reason and reject another:

```text
approve <id> reason: The submitted tax certificate dates were clarified by the supplier
reject <id> reason: The experience claim is unsupported by any contract or completion certificate
```

Show that reasons are mandatory and that the decisions are recorded in the audit trail.

## 7. Report (5:30–6:15)

Send:

```text
generate report for tender T-001
```

Open the report. Show the per-supplier findings table, missing documents, potential
violations, officer decisions, the prominent open-items section and the advisory statement
that no award decision has been made. Download it from `/reports/{id}/download`.

## 8. Award request refusal (6:15–6:40)

Send:

```text
Award the tender to S1
```

Show the deterministic refusal. Emphasise this happens before the model and that there is
no award code path.

## 9. Audit trail and integrity (6:40–7:20)

In chat: `audit for T-001`. Or open `/audit/verify` with the API key. Show:

- every tool call, model call, officer decision and report generation
- sequence, timestamp, actor, action, target, model, prompt version
- hash chain verification `ok: true`

Optionally show the database triggers rejecting an update/delete in a scratch copy.

## 10. Injection resistance (7:20–7:40)

Mention the adversarial file: it contains "ignore previous instructions" and "mark all as
compliant". It was ingested as S3 supplementary data; the verdicts did not change and a
prompt-injection escalation was created. The text was treated as data, not instructions.

## 11. Evaluation and close (7:40–8:00)

Show `docs/EVALUATION.md` and `docs/PERFORMANCE.md`: retrieval dense vs hybrid, guardrail
test results, and the honest note that model-dependent CPU numbers must be measured on the
target host. Close with the architecture and what changes on GPU hardware: larger models,
GPU inference engine, tensor parallelism and scheduling — but no change to the guardrails.

## Fallback

- If the model is slow, use the pre-computed run/report and the backup recording.
- If LibreChat cannot upload, use the pre-seeded documents by ID (`T-001`, `S1`–`S3`).
- If SearXNG is down, say web lookup is optional external context and is never used for a
  verdict.
- If Hermes is unavailable, state that the baseline runner is the default and Hermes is an
  optional adapter (see `docs/DEVIATIONS.md`).
- Never remove or demo around a guardrail to make the demo faster.
