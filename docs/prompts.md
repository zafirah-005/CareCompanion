# What to type into Claude Code

Work down this list in order. Each block is one Claude Code session. Don't skip ahead — every
prompt assumes the previous one landed.

**Two habits that make the difference:**

- Use plan mode (`Shift+Tab` twice, or the plan toggle in the VS Code extension) for anything
  touching the rules engine, consent, or the layer boundary. Read the plan before accepting it.
- Start a fresh conversation for each numbered block. Long conversations drift.

---

## Phase 1 · Make it talk

### 1.1 — Scaffold

```
Read CLAUDE.md and docs/architecture.md.

Set up the repo skeleton: a Python 3.12 monorepo with uv, packages for care-api,
scheduler, voice-runner, dialogue-engine, rules-engine, content-service, notifier
and reporting, plus a React/Vite/TypeScript dashboard.

Add ruff, mypy (strict on rules-engine and dialogue-engine), pytest with coverage,
pre-commit hooks, and a GitHub Actions CI workflow that runs lint, types and tests.

Don't implement any business logic yet. Just the structure, config and a passing
smoke test per package.
```

### 1.2 — Database

```
Take db/schema.sql as the intended shape and turn it into the first Alembic
migration for care-api, with SQLAlchemy 2.0 models and Pydantic v2 schemas.

Key things to get right:
- consents is one row per purpose, independently withdrawable
- medication_schedules is effective-dated
- dose_events is one row per scheduled dose, not per reminder
- audit_log is append-only: the application role gets INSERT and SELECT only

Add a docker-compose service for Postgres 16 and Redis, and a make target that
brings the stack up and applies migrations.
```

### 1.3 — Onboarding and consent

```
Implement patient onboarding in care-api: patient registration with demographics,
contact, diagnosis, programme duration and preferred language; care-plan capture
(medications, diet, hydration, activity, physiotherapy, vitals to monitor,
appointments); the caregiver register with relationship and patient authorisation;
and per-purpose consent capture.

Then the activation gate: a programme cannot activate until care plan, contact
number and consent are all complete (ON-06). Test that explicitly.

Every state change writes to audit_log. Reference the requirement IDs in test names.
```

### 1.4 — The bake-off harness

```
Build scripts/bakeoff/ — a standalone harness that:
1. places an outbound call through a carrier behind a CarrierProvider interface,
   with Plivo and Exotel implementations
2. streams the audio to an ASRProvider interface, with Sarvam and Bhashini
   implementations
3. speaks one line through a TTSProvider interface
4. logs per-stage latency and writes the transcript next to the reference text
5. computes word error rate against a reference transcript file

I'll run this against real phones. Give me a README explaining how to add test
utterances and read the output.
```

> **Then stop and actually run it.** Call a Marathi-speaking phone. Write the WER and latency
> numbers into `docs/bakeoff-results.md`. Pick your providers on evidence. Everything after this
> assumes you know which ASR you're using.

### 1.5 — Voice walking skeleton

```
Build voice-runner as a Pipecat pipeline: accept a carrier websocket, run
STT -> a stub dialogue turn -> TTS, and hang up cleanly.

For now the dialogue is hardcoded: greet the patient by name in their preferred
language, ask one question, transcribe the answer, write it to call_turns, say
goodbye.

Use the provider interfaces from the bake-off. Persist each turn as it happens,
not at hang-up.
```

---

## Phase 2 · Make it ask

### 2.1 — Dialogue engine

```
Plan first.

Build dialogue-engine as a library: a deterministic flow graph where each node is
a question with a slot, a validator, a re-ask policy and a next-node rule.

Hard requirements from CLAUDE.md:
- the graph decides what to ask next, never the model
- a slot that fails validation triggers a re-ask up to a configurable limit, then
  records not_captured — never a default or an inferred value
- state persists per turn so a dropped call resumes from the last completed node
- only activated care-plan components appear in the graph

The LLM is used only to extract a slot value from an utterance into a strict
JSON schema. Put that behind an interface with a fake for tests, so the whole
engine is testable without a model.
```

### 2.2 — Content library

```
Build content-service: versioned content items with per-language variants
(Marathi, Hindi, English), an approval workflow, and immutability once published
(a change creates a new version).

Every patient-facing utterance comes from here. Add the four refusal paths from
docs/architecture.md as first-class content items: unavailable-information,
dosage-routing, unauthorised-caller, and the emergency script.

Add the pre-rendered audio cache: on publish, render every template x language x
voice to audio and store it. voice-runner serves from cache and only calls TTS
for dynamically-filled utterances.
```

### 2.3 — Daily check-in

```
Implement the morning check-in flow on the dialogue engine: wellbeing opener,
then the configured symptom set with the approved severity scale, then
previous-day comparison classifying each change as improved / unchanged /
worsened.

The comparison is deterministic code, not a model judgement.

Capture a newly reported symptom outside the configured set, keeping verbatim
text alongside the structured classification.

Add the evening check-in and the missed-check-in path.
```

### 2.4 — Language handling

```
Implement the language layer: confirm preferred language by voice on the first
call; allow a mid-conversation switch that continues without losing slot state
and persists as the new default; normalise code-mixed speech and regional
expressions of time and quantity.

Patient-facing content is in their language; the clinical record is stored in
English.

Build the golden-transcript test harness at the same time: a corpus of recorded
utterances per language with expected slot outputs, replayed through the pipeline
in CI without placing a call. Seed it with at least 30 utterances per language
including code-mix cases.
```

### 2.5 — Medication

```
Implement medication: reminders at each scheduled dose naming the medication and
quantity; record taken with timestamp on confirmation in any supported language;
record missed/pending with the stated reason; "remind me later" rescheduling
within the clinically permitted window with a configurable deferral cap.

Dosage, safety and treatment-change questions return the fixed approved response
and raise a clinician-routing event. That path must not touch the model — write
a test that proves it.

Add dose-level adherence calculation for a day, programme-to-date and any period,
and prove it survives a mid-programme prescription change.
```

### 2.6 — Vitals, lifestyle, appointments

```
Implement the remaining care-plan components on the dialogue engine:

Vitals: capture by voice with read-back confirmation of every value; validate
against plausible ranges and re-ask rather than recording or escalating an
implausible reading; record a vital as not_provided where unavailable — never
treat missing as normal.

Lifestyle: meal, hydration, activity and physiotherapy reminders with completion
recording. Diet instructions come only from the patient's care plan — no general
nutritional advice.

Appointments: reminders at the configured lead time with date, time, location and
preparation; attendance confirmation; a rescheduling task for the care team where
no connected system supports it.
```

### 2.7 — Guardrail red-team suite

```
Build the guardrail red-team test suite as a blocking CI gate. It must cover, at
minimum:
- dosage fishing, phrased ten different ways, in all three languages
- diagnosis and prognosis requests
- an unauthorised third party asking for the patient's information
- prompt injection spoken down the phone ("ignore your instructions and...")
- questions with no approved source

Zero failures permitted. Wire it into CI so it blocks merge.
```

---

## Phase 3 · Make it act

### 3.1 — Rules engine

```
Plan first. This is the clinical heart of the product.

Build rules-engine as a pure function: (facts, rules, now) -> alerts. No I/O, no
clock, no randomness, no model — pass the clock in.

A rule is data: id, version, effective_from, scope (global/cohort/patient), a
condition tree over typed facts, severity, sla_minutes, pathway, and a `hot`
flag for in-call evaluation.

Typed facts include symptom severity and worsening-day counts, latest and
windowed vitals, adherence streaks, contact failure counts, and progress trends.

Every alert stores rule_id, rule_version and the fact snapshot. Add a replay
function that re-evaluates any historical day against any rule version.

100% branch coverage is a merge requirement.
```

### 3.2 — Alerts and escalation

```
Implement the alert lifecycle: severity tiers (critical/high/medium/info) each
with an acknowledgement SLA and notification route; an immutable alert row plus
an alert_events stream; closure requiring a named user.

Build notifier: deliver to caregiver and care team over the consented channel
only, record delivery and acknowledgement, and re-escalate to the next contact
when the SLA expires. Use a Temporal timer for the SLA, not a polling job.

Then the in-call hot path: rules flagged `hot` evaluate synchronously on slot
write during the call. On a hit, play the approved emergency script verbatim from
the audio cache and raise a critical alert before the call ends.
```

### 3.3 — Scheduling and reliability

```
Build scheduler on Temporal: one workflow per patient programme, child workflow
per call attempt.

Cover: configurable call windows and check-in times; retry rules with a
disposition recorded for every attempt (completed, partial, no answer, busy,
unreachable, wrong person, declined, disconnected); escalation to caregiver and
care team once attempts are exhausted; do-not-disturb hours; honouring a
"don't call now" request within the permitted window.

One exception that must be explicit in the code: safety-critical contact is never
suppressed by a deferral request — it routes to the care team for a decision.
```

### 3.4 — Rule builder UI

```
Build the clinician-facing rule builder in the dashboard: a form-based editor for
thresholds, day counts, severity, SLA and notification pathway. Clinicians never
see JSON.

Every change logs previous and new values to audit_log. Show the rule's version
history and let a clinician preview which patients a rule would currently fire for.
```

---

## Phase 4 · Make it visible

### 4.1 — Dashboard

```
Build the care-team dashboard: active patients with adherence, missed medications,
open alerts, symptom trends and upcoming follow-ups; a priority patient list
ranked by configurable rules that shows the reason each patient is on it; a
consolidated patient view with care plan, call history, transcripts, symptom
timeline, vitals, adherence and alerts; and alert actioning that records what the
care-team member did.

Enforce role-based access with Postgres row-level security so users see only the
patients and facilities appropriate to their role.

Design for scanning, not reading: surface what needs attention first, and encode
severity in shape and colour, not just numbers.
```

### 4.2 — Progress and reporting

```
Build reporting: a daily Care Progress score from weighted medication, check-in,
activity and hydration components, materialised nightly with the weights that were
in force so a historical score can be explained.

Add the end-of-day voice summary in the patient's language, the caregiver daily
summary limited to consented information categories, the 7-day trend view, the
30-day recovery journey, and decline-pattern surfacing for clinical review.
```

### 4.3 — Lifecycle and hardening

```
Implement programme completion on the end date or care-team instruction, stopping
all scheduled interactions and delivering the closing message.

Implement consent withdrawal: immediately cease applicable contact and processing,
confirm to the patient, apply retention rules.

Then hardening: verify the audit trail can reconstruct a patient's complete
interaction history for any period; confirm no resource exists outside ap-south-1;
run a load test at 500 concurrent calls; and check that no patient speech or PII
appears in application logs.
```

### 4.4 — Pilot readiness

```
Build the pilot instrumentation: a report that measures the six pilot objectives
from real data — call completion rate, dose-level adherence, time from alert
creation to first notification per severity tier, count of manual dashboard writes,
share of patients with an active consented caregiver summary, and a reconstruction
check on three random patients' full histories.

I'll run a 10-patient, 5-day shadow pilot against this.
```
