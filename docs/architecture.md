# Architecture

Reference for the whole build. The binding constraints are in `CLAUDE.md`; this is the
explanation behind them.

## The three-layer split

The controlling principle — *"the AI conducts the conversation; the clinician owns every
decision"* — is an architecture, not a prompt instruction.

**Layer 1 · Understanding (LLM allowed).** ASR post-correction, intent classification, slot
extraction into a strict JSON schema. Code-mixed speech and regional expressions of time and
quantity — "do goli", "sakali" — are normalised here. Output is schema-validated; anything that
fails validation triggers a re-ask, never a guess.

**Layer 2 · Expression (LLM constrained).** The model may *select* an approved template and fill
its declared variables. It may not author clinical sentences. Rendered output is validated
against the template's allowed variable set before it reaches TTS, and the delivered answer is
stamped with the content version in force.

**Layer 3 · Decision (no LLM, ever).** A deterministic dialogue graph plus a clinician-configured
rules engine. What a dose is, whether a trend is worsening, whether to alert, what may be
disclosed to whom. Pure functions over typed facts — replayable, unit-testable, identical every
time.

The commercial reason: a clinical customer will ask "what stops it inventing a dosage?" The
answer cannot be "we told it not to." The answer is that the dosage path never reaches a model —
it is a code branch returning a fixed approved string. That is demonstrable in a unit test, and
unit tests are what pass audits.

## Anatomy of a call

1. Temporal timer fires inside the patient's configured call window
2. Preflight gate — consent valid, programme active, not in DND, attempts not exhausted.
   A failed gate is recorded with a disposition, never silently skipped
3. Carrier API places the call; the answer webhook returns a stream instruction pointing at a
   `voice-runner` websocket
4. Identify the answerer. If not the patient, withhold clinical content until authorisation is
   confirmed against the caregiver register
5. Language handshake — confirm preferred language by voice, or by the keypad menu (1 Hindi,
   2 Marathi, 3 English) where the line has a keypad; accept a mid-call switch without
   losing slot state
6. Walk the graph: wellbeing opener → symptom set → vitals → medication → activated lifestyle
   components → appointments → closing summary. One question at a time, configurable pace.
   Only activated care-plan components appear
7. **Red-flag check on every slot write.** Emergency rules evaluate *synchronously, in-call*, the
   moment a value lands. On a hit the approved emergency script plays verbatim and a critical
   alert fires before the call ends. Everything else evaluates post-call
8. Persist every turn immediately, not at hang-up. A dropped call resumes from the last completed
   node rather than restarting
9. Close out — transcript finalised, recording sealed to object-lock storage, disposition recorded
10. Full rules pass over the day's fact snapshot → alerts → notifier dispatch → Temporal arms the
    acknowledgement SLA timer, which re-escalates if it expires

## The pre-rendered audio cache

Most of what the companion says is templated. Pre-render every approved template × language ×
voice to audio at content-publish time and serve from cache. Three wins: TTS cost collapses to
the few dynamically-filled utterances, first-audio latency drops to a disk read, and the
emergency script is byte-identical every time it plays — which is what "verbatim" demands.

## The four refusal paths

| Trigger | Behaviour | Ref |
|---|---|---|
| No approved source for the question | Say plainly it is unavailable, generate nothing, offer routing, log the question verbatim | `KQ-02` `KQ-05` |
| Dosage, diagnosis, prognosis, treatment change | Fixed approved response, mandatory clinician routing event — never reaches the model | `MD-07` `KQ-03` |
| Speech not understood after N re-asks | Record as unanswered, retain the audio segment. Never a default, never an inference | `CV-04` `CV-05` |
| Caller not authorised for what they asked | Approved refusal script; disclosure limited to authorised individuals and categories | `GV-01` `GV-02` `CV-09` |

## Data shapes that matter

The rest of the schema is conventional. These are not:

- **`consents`** — one row per *purpose* (voice contact, recording, processing, caregiver
  disclosure), each independently withdrawable. Makes partial withdrawal a data question, and
  lets the preflight gate check exactly the consent the next action needs.
- **`medication_schedules`** — effective-dated. A prescription change writes a new row from its
  effective date; historical dose events keep pointing at the schedule in force. Adherence
  history survives prescription changes intact.
- **`dose_events`** — one row per *scheduled dose*, created ahead of time, state
  `pending → taken / missed / deferred`, with a deferral counter and reason. Dose-level adherence
  is then a count, computable for any window.
- **`symptom_reports`** — structured classification *and* verbatim text side by side, so a symptom
  outside the configured set is captured without being forced into a taxonomy.
- **`call_turns`** — written during the call, not after. Node id, slot, raw ASR, normalised value,
  confidence, re-ask count. This is what makes resumption and the low-confidence review queue
  possible.
- **`alerts`** — immutable creation row plus an `alert_events` stream. Closure requires a named
  user; the action taken stays in the patient record.
- **`audit_log`** — append-only, monthly partitions, no UPDATE or DELETE grant on the application
  role. Enforced by permissions, not convention.

## Risks, in order

**1 · Marathi ASR over telephony audio.** Published Indic ASR figures are roughly 12–18% WER on
clean speech but 22–30% on telephony audio — and our users are elderly, often unwell, on 8 kHz
codec-compressed mobile lines. This decides whether the product works.

Mitigations, all of them: read-back confirmation on every numeric value; vocabulary biasing with
the patient's own drug names and care-plan terms; DTMF fallback for numbers and yes/no; "record
as unanswered" as the honest default instead of a guess; a low-confidence review queue where a
care-team member listens to the clip; and provider pluggability so the ASR can be swapped in days.
Phase 1's bake-off exists to quantify this before anything is built on top of it.

**2 · Clinical content is an external dependency.** Phases 3 and 4 stall without an approved content
library and signed rule fixtures. Get provisional English content by week 4, translations by
week 8. Treat the clinician's time as a deliverable with named dates.

**3 · Latency.** Target under 1.2 s from patient stopping to first audio. Colocate voice-runner,
STT and TTS in `ap-south-1`; use the pre-rendered cache; stream TTS for dynamic utterances;
measure a per-stage budget from week 1. Elderly patients tolerate a beat of silence better than
being interrupted — tune for graceful pacing over raw speed.

**4 · Regulatory lead time.** DLT/TRAI registration for outbound calling, and DPDP consent-notice
wording in all three languages. Neither is hard; both can block a launch date. Start week 1.

## Residency

Every service, queue, bucket and log group is pinned to `ap-south-1`. A Terraform guardrail fails
the plan if any resource is created elsewhere — residency enforced in CI, not in a policy
document.

DPDP currently permits cross-border transfer unless the government notifies restricted countries,
so "must stay in India" is a clinical-trust requirement rather than a statutory
one today. Build India-only anyway: repatriating a running platform later is far more expensive.

## Cost per call

Order-of-magnitude at current published rates, for a four-minute morning check-in.

| Component | Basis | Per call |
|---|---|---|
| Telephony | ~₹1.20/min × 4 min | ₹4.80 |
| Speech-to-text | ₹30/hour × 4 min | ₹2.00 |
| Text-to-speech | ₹30/10K chars, mostly served from cache | ₹1.00 |
| LLM | ~15 turns of extraction and template selection | ₹1.10 |
| **Morning check-in** | | **≈ ₹9** |
| **Per patient-day** | with a shorter evening check-in | **≈ ₹15** |
| **Per patient** | 30-day programme | **≈ ₹450** |

A 50-patient, 30-day pilot is roughly ₹25,000 in usage. The economics are not the constraint —
ASR quality is.
