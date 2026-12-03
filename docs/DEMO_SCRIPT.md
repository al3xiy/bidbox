# Demo script (target about 8 minutes)

## Pre-demo checklist

- Stack healthy: `GET https://agent.${DOMAIN}/health` returns `status: ok` (or
  `degraded` only for SearXNG if intentionally disabled).
- Models pulled and warm: `docker compose exec ollama ollama list`; send one warm-up
  message before the demo.
- A real Kenyan tender PDF and at least one supplier submission ready to upload.
- Official regulation PDFs available if they are not already ingested.
- Open http://localhost:8000 and verify the status indicator says **Agent online**.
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

## 3. Upload the tender and suppliers (1:15–2:30)

Click **New tender**, enter the tender ID and title, choose the PDF and upload it. Then click
**+ Supplier**, add the supplier name and upload its submission documents. Repeat for more
suppliers. Show that the tender workspace now lists the suppliers.

Ask:

```text
Summarise the requirements for tender <id>
```

Show the extracted requirements, and point out the live step timer while the model reads
the tender.

## 4. Evaluate the suppliers (2:30–4:00)

Click **Evaluate suppliers** (or type the same request). Watch live progress: per-supplier
and per-requirement updates with elapsed time, verdict and confidence. Expand any check to
show the quoted evidence, document reference and regulation citation.

## 5. Findings and edge cases (4:00–5:00)

Open the **Findings** tab. Point out that every `met` finding has a verbatim quote and
document reference. Show any missing, expired or unclear evidence and note that ambiguous
items are escalated. The report does not name a winner.

## 6. Review queue and officer decisions (5:00–5:50)

Open the **Review** tab. Approve one item and reject another, each with a written reason
using the modal. Show that reasons are mandatory and that the decisions are recorded in
the audit trail.

## 7. Report (5:50–6:30)

Ask the agent to **Compile the report** or use the quick action. Open the report from the
**Reports** tab. Show the per-supplier findings table, missing documents, potential
violations, officer decisions, the prominent open-items section and the advisory statement
that no award decision has been made.

## 8. Award request refusal (6:30–6:50)

Send:

```text
Award the tender to <supplier label>
```

Show the deterministic refusal. Emphasise this happens before the model and that there is
no award code path.

## 9. Audit trail, logs and integrity (6:50–7:30)

Open the **Audit** tab and the **Logs** tab. Show:

- every tool call, model call, officer decision and report generation
- sequence, timestamp, actor, action, target, model, prompt version
- hash chain verification `ok: true`

Optionally show the database triggers rejecting an update/delete in a scratch copy.

## 10. Conversation memory and new chat (7:30–7:50)

Click **New chat**. Point out that the previous conversation remains in the sidebar and can
be reopened. Send a follow-up question in the original conversation to show that the agent
receives the conversation history.

## 11. Evaluation and close (7:50–8:00)

Show `docs/EVALUATION.md` and `docs/PERFORMANCE.md`: retrieval dense vs hybrid, guardrail
test results, and the honest note that model-dependent CPU numbers must be measured on the
target host. Close with the architecture and what changes on GPU hardware: larger models,
GPU inference engine, tensor parallelism and scheduling — but no change to the guardrails.

## Fallback

- If the model is slow, use the pre-computed run/report and the backup recording.
- If a large PDF is slow, use a shorter tender excerpt or pre-extract requirements before
  the audience arrives. The UI keeps the step timer visible while the model works.
- If a scanned PDF has no extractable text, show the upload error and explain that OCR is
  not part of this prototype.
- If SearXNG is down, say web lookup is optional external context and is never used for a
  verdict.
- If Hermes is unavailable, state that the baseline runner is the default and Hermes is an
  optional adapter (see `docs/DEVIATIONS.md`).
- Never remove or demo around a guardrail to make the demo faster.
