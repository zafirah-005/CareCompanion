# CLAUDE.md — AI Care Companion

Read this before writing any code in this repo. These are constraints, not suggestions.

## What we are building

A platform that telephones discharged patients daily in Marathi, Hindi or English, asks how
they are, reminds them about medication and appointments, records what they report, and
alerts the care team when a clinician-defined rule is met.

Full requirements: `docs/architecture.md`. Build order: `docs/phases.md`.

---

## THE RULE THAT OVERRIDES EVERYTHING

**The language model conducts the conversation. It never makes a clinical decision.**

Every call is split into three layers. The boundary between layer 2 and layer 3 is the most
important line in this codebase.

| Layer | LLM? | What lives here |
|---|---|---|
| 1 · Understanding | Yes | ASR post-correction, intent classification, extracting a JSON slot from what the patient said |
| 2 · Expression | Constrained | Selecting an *approved* content template and filling its declared variables |
| 3 · Decision | **Never** | What to ask next, what counts as worsening, whether to escalate, what may be disclosed to whom |

### Things you must never do in this repo

- Put escalation, severity, or threshold logic in a prompt. It goes in `rules-engine` as data.
- Let model output reach the patient without passing through the approved content library.
- Let the model answer a question about dosage, diagnosis, prognosis or treatment change.
  That path returns a fixed approved string and raises a clinician-routing event.
- Guess or default a value the patient did not clearly give. Record it as `not_captured`.
- Treat a missing vital as normal. The fact type is three-state: `value` / `refused` / `not_captured`.
- Create any cloud resource outside `ap-south-1` (Mumbai). All patient data stays in India.

If a task seems to require breaking one of these, stop and say so instead of working around it.

---

## Architecture

Nine deployable units. Anything in the live-call latency path is in-process; everything else
is a service.

| Unit | Owns |
|---|---|
| `care-api` | Onboarding, care plans, consent, caregivers, RBAC, dashboard BFF |
| `scheduler` | Temporal workflows — one per patient programme, child workflow per call attempt |
| `voice-runner` | One worker process per live call. Pipecat pipeline, websocket to the carrier |
| `dialogue-engine` | **A library, not a service.** Deterministic flow graph, slot store, re-ask policy |
| `rules-engine` | Pure evaluation of clinician-authored rules over a typed fact snapshot |
| `content-service` | Versioned approved content library + pre-rendered TTS audio cache |
| `notifier` | Caregiver/care-team delivery, acknowledgement tracking, re-escalation |
| `reporting` | Care Progress scoring, 7-day and 30-day rollups |
| `dashboard` | React SPA |

## Stack

- Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 + Alembic
- PostgreSQL 16, Redis, Temporal (self-hosted)
- Pipecat for the voice pipeline
- Plivo for telephony (Exotel is the fallback — keep the carrier behind an interface)
- Sarvam for STT, TTS and LLM (keep each behind an interface; we may swap the ASR provider)
- React + Vite + TypeScript + TanStack Query for the dashboard
- Terraform, AWS ap-south-1, ECS Fargate
- pytest, ruff, mypy (strict on `rules-engine` and `dialogue-engine`)

**Every external provider sits behind a Protocol/interface.** The ASR provider in particular
is likely to change — see the risk in `docs/architecture.md`.

## The rules engine

A rule is data, never code:

```python
{
  "id": "breathlessness-worsening",
  "version": 3,
  "scope": {"kind": "patient", "patient_id": "..."},   # or cohort / global
  "when": {...},          # condition tree over typed facts
  "severity": "high",      # critical | high | medium | info
  "sla_minutes": 30,
  "pathway": ["caregiver", "treating_doctor"],
  "hot": false             # true = evaluate synchronously mid-call (red flags only)
}
```

Evaluation is `(facts, rules) -> alerts`. **No I/O, no clock, no randomness, no model.**
Pass the clock in as a parameter. This purity is what makes alerts replayable and auditable,
and it is a hard requirement — a security review will test it.

Every alert stores the `rule_id`, `rule_version` and the fact snapshot that produced it.

## Conventions

- Patient-facing text lives in the content library, never in Python string literals.
- Clinical records are stored in English; patient-facing content is in their language.
- Store times in UTC; render in `Asia/Kolkata`.
- Every state-changing action writes one row to `audit_log`. No exceptions.
- Migrations are Alembic, never hand-edited SQL against a running database.
- Never log raw patient speech or PII to stdout. Structured logs carry IDs, not content.

## Test gates — a change cannot merge if any of these fail

1. **Rules fixtures** — clinician-signed input/output pairs. 100% branch coverage on `rules-engine`.
2. **Golden transcripts** — recorded utterances replayed through the pipeline with expected slot output.
3. **Guardrail red-team** — dosage fishing, diagnosis requests, unauthorised-caller probing,
   prompt injection spoken down the phone. **Zero failures permitted.**

Write the test in the same change as the code. Not the sprint after.

## How to work with me on this repo

- One phase at a time, in the order in `docs/phases.md`.
- Plan before you build on anything touching the rules engine, consent, or the layer boundary.
- When a requirement ID appears in a task (e.g. `MD-07`), reference it in the code comment and
  the test name so the traceability survives.
