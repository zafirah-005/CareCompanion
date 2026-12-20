# Build phases

Four phases, 18 weeks. Each one only starts when the previous one works on a real phone call.

**Talk → Ask → Act → Show**

---

## Phase 1 · Make it talk — weeks 1–5

Get a real call working end to end, and get a patient into the system.

**Build**

- Terraform footprint in `ap-south-1` with a CI guardrail that fails on any resource outside it
- Postgres schema v1 (`db/schema.sql`) as the first Alembic migration
- `care-api`: patient registration, care-plan capture, caregiver register, per-purpose consent,
  and the activation gate that blocks a programme without care plan, contact and consent
- The `audit_log` spine — built now, before there is anything to audit
- `voice-runner` walking skeleton: place a call, stream audio, speak one line, transcribe one reply

**The bake-off — do this in week 1, before anything else**

Place real calls through Plivo *and* Exotel. Run the audio through Sarvam, Bhashini and a
self-hosted AI4Bharat model. Measure word error rate on 8 kHz telephony audio in all three
languages, and turn latency. Write the numbers down. Pick a provider on evidence.

Start DLT/TRAI registration the same week — it has external lead time.

**Done when** the system calls your phone, greets you in Marathi, correctly transcribes your
reply, and a patient cannot be activated without consent.

---

## Phase 2 · Make it ask — weeks 6–11

The actual conversation. This is the core of the product and the biggest phase.

**Build**

- `dialogue-engine`: deterministic flow graph, slot store, re-ask policy, mid-call resumption
- Language handshake, mid-call language switching, code-mix normalisation
- Answerer identification — withhold clinical content until authorisation is confirmed
- Daily check-in: wellbeing opener, symptom set, previous-day comparison
- Medication reminders, dose states, deferrals with clinical windows
- Meals, hydration, activity, physiotherapy
- Voice-reported vitals with read-back confirmation and plausibility checks
- Appointment reminders and confirmation
- `content-service`: versioned content library, the four refusal paths, pre-rendered audio cache
- The golden-transcript test harness — built alongside, not after

**Done when** a full morning check-in runs start to finish in all three languages, survives a
deliberate mid-call disconnect, and records unanswered items as unanswered.

---

## Phase 3 · Make it act — weeks 12–15

Rules, alerts, escalation, reliability.

**Build**

- `rules-engine` as a pure function, plus the clinician-facing rule builder in the dashboard
- Severity tiers with acknowledgement SLAs
- The in-call red-flag hot path — emergency rules evaluate synchronously on slot write
- `notifier`: caregiver and care-team delivery, acknowledgement tracking, re-escalation
- Retry policy, call dispositions, do-not-disturb windows
- Safety-critical contact is never suppressed by a deferral request

**Done when** a clinician configures a threshold in the UI, a test call breaches it, the alert
fires with the right severity, reaches a real phone, and re-escalates when nobody acknowledges.

---

## Phase 4 · Make it visible — weeks 16–18

Dashboard, reporting, pilot.

**Build**

- Care-team dashboard: patient list, priority ranking with stated reasons, consolidated patient
  view, alert actioning, role-based access
- Care Progress scoring, end-of-day voice summary, caregiver daily summary
- 7-day and 30-day views, decline-pattern surfacing
- Programme completion and closing message

**Then run a shadow pilot:** 10 real discharged patients, 5 days, with the care team also
calling manually so you can compare.

**Done when** the six pilot objectives are measured and reported from real pilot data.

---

## The cut line

If the schedule slips, these come out first, in this order. They are the lowest-priority
(*Should*) items — decide this now, not in week 15.

1. `ON-07` HIS/prescription import
2. `AP-05` repeated missed-appointment flagging
3. `KQ-05` content-gap logging
4. `PL-02` pause and resume
5. `PL-04` partial consent withdrawal
