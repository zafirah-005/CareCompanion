-- AI Care Companion — starting schema
--
-- This is the intended SHAPE, not the final migration. Turn it into the first Alembic
-- migration (see docs/prompts.md 1.2). The comments explain the non-obvious choices —
-- keep them.
--
-- Conventions: UUID primary keys, timestamptz stored in UTC, soft delete nowhere
-- (this is a clinical record; nothing is deleted, only superseded or erased on consent
-- withdrawal under an explicit retention policy).

CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "citext";

-- ---------------------------------------------------------------------------
-- Enums
-- ---------------------------------------------------------------------------

CREATE TYPE language_code       AS ENUM ('mr', 'hi', 'en');
CREATE TYPE programme_status    AS ENUM ('draft', 'active', 'paused', 'completed', 'withdrawn');
CREATE TYPE consent_purpose     AS ENUM ('voice_contact', 'call_recording', 'data_processing', 'caregiver_disclosure');
CREATE TYPE consent_state       AS ENUM ('granted', 'withdrawn');
CREATE TYPE dose_state          AS ENUM ('pending', 'taken', 'missed', 'deferred');
CREATE TYPE capture_state       AS ENUM ('value', 'refused', 'not_captured');
CREATE TYPE symptom_trend       AS ENUM ('improved', 'unchanged', 'worsened', 'new', 'unknown');
CREATE TYPE call_direction      AS ENUM ('outbound', 'inbound');
CREATE TYPE call_disposition    AS ENUM ('completed', 'partial', 'no_answer', 'busy', 'unreachable',
                                         'wrong_person', 'declined', 'disconnected', 'skipped_dnd',
                                         'skipped_no_consent');
CREATE TYPE alert_severity      AS ENUM ('critical', 'high', 'medium', 'info');
CREATE TYPE alert_state         AS ENUM ('open', 'acknowledged', 'actioned', 'closed');
CREATE TYPE rule_scope_kind     AS ENUM ('global', 'cohort', 'patient');
CREATE TYPE appointment_state   AS ENUM ('scheduled', 'confirmed', 'declined', 'uncertain',
                                         'attended', 'missed', 'reschedule_requested');

-- ---------------------------------------------------------------------------
-- People
-- ---------------------------------------------------------------------------

CREATE TABLE facilities (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name          text NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE users (                     -- care-team members, not patients
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    facility_id   uuid NOT NULL REFERENCES facilities(id),
    full_name     text NOT NULL,
    email         citext,
    role          text NOT NULL,         -- clinician | nurse | care_coordinator | admin
    is_active     boolean NOT NULL DEFAULT true,
    created_at    timestamptz NOT NULL DEFAULT now()
);
-- DB-05: row-level security policies scope every patient query by facility_id.

CREATE TABLE patients (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    facility_id       uuid NOT NULL REFERENCES facilities(id),
    full_name         text NOT NULL,
    date_of_birth     date,
    phone_e164        text NOT NULL,
    preferred_language language_code NOT NULL,
    diagnosis         text,
    discharged_on     date,
    treating_user_id  uuid REFERENCES users(id),
    created_at        timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX patients_phone_active_idx ON patients (phone_e164);
-- CV-01 identifies inbound callers by number, so it must resolve to one patient.

CREATE TABLE caregivers (
    id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id            uuid NOT NULL REFERENCES patients(id),
    full_name             text NOT NULL,
    relationship          text NOT NULL,
    phone_e164            text NOT NULL,
    preferred_language    language_code,
    -- GV-02: what this individual is authorised to receive, e.g.
    -- ['medication_adherence','appointments','alerts'] — never assume "all".
    authorised_categories text[] NOT NULL DEFAULT '{}',
    is_primary            boolean NOT NULL DEFAULT false,
    created_at            timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Consent — ON-04, PL-03, PL-04
-- Exactly one row per PURPOSE, each independently withdrawable. This is what
-- makes partial withdrawal a data question instead of a code change, and it is
-- what the preflight gate checks before every call.
--
-- The row is UPDATED in place as consent transitions (grant -> withdraw ->
-- re-grant, ...) — it holds CURRENT state, not history. The historical trail
-- (who changed what, when, from what to what) lives in audit_log (GV-04:
-- before/after on every config change), which is the append-only record, not
-- this table. A plain unique constraint is therefore correct here: there is
-- only ever one row per (patient_id, purpose), full stop.
-- ---------------------------------------------------------------------------

CREATE TABLE consents (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id    uuid NOT NULL REFERENCES patients(id),
    purpose       consent_purpose NOT NULL,
    state         consent_state NOT NULL,
    granted_at    timestamptz,
    withdrawn_at  timestamptz,
    -- The exact notice text and language shown at capture. DPDP requires the
    -- notice in the data principal's language; keep the evidence.
    notice_version text NOT NULL,
    notice_language language_code NOT NULL,
    captured_by_user_id uuid REFERENCES users(id),
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX consents_current_idx ON consents (patient_id, purpose);

-- ---------------------------------------------------------------------------
-- Care plan
-- ---------------------------------------------------------------------------

CREATE TABLE care_programmes (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id        uuid NOT NULL REFERENCES patients(id),
    status            programme_status NOT NULL DEFAULT 'draft',
    starts_on         date NOT NULL,
    ends_on           date NOT NULL,
    -- ON-05: call windows, check-in times, retry rules, DND hours.
    call_config       jsonb NOT NULL DEFAULT '{}',
    -- LS-06 / PR-01: which components are activated, and their progress weights.
    activated_components text[] NOT NULL DEFAULT '{}',
    progress_weights  jsonb NOT NULL DEFAULT '{}',
    activated_at      timestamptz,
    completed_at      timestamptz,
    -- 4.3: distinct from completed_at — stopped by a withdrawn always-required
    -- consent purpose, not by running its full course.
    withdrawn_at      timestamptz,
    created_at        timestamptz NOT NULL DEFAULT now()
);
-- ON-06: activation is blocked until care plan, phone and consent are complete.
-- Enforce in the service layer AND assert it in a test.

CREATE TABLE medications (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    programme_id  uuid NOT NULL REFERENCES care_programmes(id),
    name          text NOT NULL,          -- as prescribed, English
    -- Spoken forms per language, used for TTS and for ASR vocabulary biasing.
    spoken_names  jsonb NOT NULL DEFAULT '{}',
    form          text,                   -- tablet | syrup | injection | ...
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- MD-09: EFFECTIVE-DATED. A prescription change writes a NEW row from its
-- effective date. Historical dose_events keep pointing at the schedule that was
-- in force, so adherence history survives prescription changes intact.
CREATE TABLE medication_schedules (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    medication_id   uuid NOT NULL REFERENCES medications(id),
    quantity        text NOT NULL,        -- "1 tablet", "5 ml" — as prescribed, never computed
    times_of_day    time[] NOT NULL,
    -- Maximum minutes a dose may be deferred by (MD-04). Clinical, not arbitrary.
    deferral_window_minutes integer NOT NULL DEFAULT 60,
    max_deferrals   integer NOT NULL DEFAULT 2,
    effective_from  date NOT NULL,
    effective_to    date,                 -- null = current
    created_at      timestamptz NOT NULL DEFAULT now()
);

-- MD-10: one row per SCHEDULED DOSE, created ahead of time by the scheduler.
-- Adherence is then a count over a window — no recomputation, no ambiguity
-- about what "should" have been taken.
CREATE TABLE dose_events (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id      uuid NOT NULL REFERENCES patients(id),
    schedule_id     uuid NOT NULL REFERENCES medication_schedules(id),
    scheduled_for   timestamptz NOT NULL,
    state           dose_state NOT NULL DEFAULT 'pending',
    confirmed_at    timestamptz,
    deferral_count  integer NOT NULL DEFAULT 0,
    reason          text,                 -- MD-03, patient's stated reason
    call_id         uuid,                 -- FK added after call_attempts
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX dose_events_patient_time_idx ON dose_events (patient_id, scheduled_for);

CREATE TABLE care_activities (           -- LS-01..05: meals, hydration, walking, physio
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    programme_id  uuid NOT NULL REFERENCES care_programmes(id),
    kind          text NOT NULL,          -- meal | hydration | activity | physiotherapy
    target        jsonb NOT NULL,         -- shape depends on kind
    times_of_day  time[] NOT NULL DEFAULT '{}',
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE activity_events (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id    uuid NOT NULL REFERENCES patients(id),
    activity_id   uuid NOT NULL REFERENCES care_activities(id),
    occurred_on   date NOT NULL,
    completed     boolean,
    capture       capture_state NOT NULL DEFAULT 'not_captured',
    detail        jsonb NOT NULL DEFAULT '{}',   -- LS-05: pain or difficulty reported
    call_id       uuid,
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- VT-03: thresholds are per-patient, set by a clinician. Never a global default
-- masquerading as a clinical decision.
CREATE TABLE vitals_config (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    programme_id  uuid NOT NULL REFERENCES care_programmes(id),
    vital         text NOT NULL,          -- bp_systolic | bp_diastolic | glucose | spo2 | temperature | pulse | weight
    unit          text NOT NULL,
    plausible_min numeric NOT NULL,       -- VT-02: below/above this we RE-ASK, not record
    plausible_max numeric NOT NULL,
    set_by_user_id uuid REFERENCES users(id),
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE vital_readings (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id    uuid NOT NULL REFERENCES patients(id),
    vital         text NOT NULL,
    -- VT-05: three-state. A missing vital is NEVER normal. Downstream code must
    -- branch on `capture`, never on `value IS NULL`.
    capture       capture_state NOT NULL,
    value         numeric,
    confirmed_by_readback boolean NOT NULL DEFAULT false,   -- VT-01
    reported_at   timestamptz NOT NULL,
    call_id       uuid,
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX vital_readings_patient_idx ON vital_readings (patient_id, vital, reported_at DESC);

CREATE TABLE appointments (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    programme_id  uuid NOT NULL REFERENCES care_programmes(id),
    kind          text NOT NULL,          -- doctor | lab | therapy | follow_up
    scheduled_for timestamptz NOT NULL,
    location      text,
    preparation   text,                   -- AP-01: fasting, bring reports, etc.
    lead_time_hours integer NOT NULL DEFAULT 24,
    state         appointment_state NOT NULL DEFAULT 'scheduled',
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Symptoms
-- ---------------------------------------------------------------------------

CREATE TABLE symptoms_config (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    programme_id  uuid NOT NULL REFERENCES care_programmes(id),
    symptom       text NOT NULL,          -- pain | weakness | dizziness | breathlessness | ...
    scale         text NOT NULL,          -- the APPROVED severity scale id, from content library
    ask_order     integer NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- CI-04: structured classification AND verbatim text side by side, so a symptom
-- outside the configured set is captured without being forced into a taxonomy.
CREATE TABLE symptom_reports (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id    uuid NOT NULL REFERENCES patients(id),
    symptom       text NOT NULL,
    is_configured boolean NOT NULL,       -- false = newly reported, outside the set
    capture       capture_state NOT NULL,
    severity      integer,
    trend         symptom_trend NOT NULL DEFAULT 'unknown',   -- CI-03, computed deterministically
    verbatim      text,                   -- what the patient actually said
    reported_on   date NOT NULL,
    call_id       uuid,
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX symptom_reports_patient_idx ON symptom_reports (patient_id, symptom, reported_on DESC);

-- ---------------------------------------------------------------------------
-- Calls
-- ---------------------------------------------------------------------------

CREATE TABLE call_attempts (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id        uuid NOT NULL REFERENCES patients(id),
    programme_id      uuid NOT NULL REFERENCES care_programmes(id),
    direction         call_direction NOT NULL,
    purpose           text NOT NULL,      -- morning_checkin | evening_checkin | medication | ...
    attempt_number    integer NOT NULL DEFAULT 1,
    carrier_call_id   text,
    -- CM-07: EVERY attempt gets a disposition, including ones we chose not to place.
    disposition       call_disposition,
    answered_by_patient boolean,          -- CV-09
    language_used     language_code,
    started_at        timestamptz,
    ended_at          timestamptz,
    recording_uri     text,               -- object-lock storage, CV-08
    transcript_uri    text,
    resumed_from_node text,               -- CM-05
    created_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX call_attempts_patient_idx ON call_attempts (patient_id, created_at DESC);

ALTER TABLE dose_events     ADD CONSTRAINT dose_events_call_fk     FOREIGN KEY (call_id) REFERENCES call_attempts(id);
ALTER TABLE activity_events ADD CONSTRAINT activity_events_call_fk FOREIGN KEY (call_id) REFERENCES call_attempts(id);
ALTER TABLE vital_readings  ADD CONSTRAINT vital_readings_call_fk  FOREIGN KEY (call_id) REFERENCES call_attempts(id);
ALTER TABLE symptom_reports ADD CONSTRAINT symptom_reports_call_fk FOREIGN KEY (call_id) REFERENCES call_attempts(id);

-- Written DURING the call, not at hang-up. This table is what makes resumption
-- (CM-05) and the low-confidence review queue possible.
CREATE TABLE call_turns (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    call_id         uuid NOT NULL REFERENCES call_attempts(id),
    sequence        integer NOT NULL,
    node_id         text NOT NULL,        -- dialogue graph node
    slot            text,
    prompt_content_id uuid,               -- which approved content item we spoke
    prompt_content_version integer,       -- KQ-04: attribute every answer to a version
    raw_asr         text,
    normalised_value jsonb,
    asr_confidence  numeric,
    reask_count     integer NOT NULL DEFAULT 0,
    capture         capture_state NOT NULL DEFAULT 'not_captured',
    occurred_at     timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX call_turns_seq_idx ON call_turns (call_id, sequence);

-- ---------------------------------------------------------------------------
-- Content library — KQ-01..05
-- ---------------------------------------------------------------------------

CREATE TABLE content_items (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    key           text NOT NULL UNIQUE,   -- e.g. 'emergency.chest_pain', 'refusal.no_source'
    kind          text NOT NULL,          -- question | reminder | answer | script
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- Immutable once published. A change creates a new version.
CREATE TABLE content_versions (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    content_id    uuid NOT NULL REFERENCES content_items(id),
    version       integer NOT NULL,
    language      language_code NOT NULL,
    body          text NOT NULL,
    variables     text[] NOT NULL DEFAULT '{}',   -- the ONLY variables the model may fill
    audio_uri     text,                   -- pre-rendered TTS, filled at publish time
    approved_by   text NOT NULL,          -- named clinician
    approved_at   timestamptz NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX content_versions_idx ON content_versions (content_id, version, language);

-- KQ-05: every declined answer, with the question asked, for content-gap analysis.
CREATE TABLE content_gaps (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id    uuid REFERENCES patients(id),
    call_id       uuid REFERENCES call_attempts(id),
    question_verbatim text NOT NULL,
    language      language_code NOT NULL,
    routed_to     text,                   -- clinician | care_team | none
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Rules and alerts — ES-01..08
-- ---------------------------------------------------------------------------

CREATE TABLE rules (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    key           text NOT NULL UNIQUE,   -- rules-engine keys a rule by this value
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE rule_versions (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    rule_id         uuid NOT NULL REFERENCES rules(id),
    version         integer NOT NULL,
    scope_kind      rule_scope_kind NOT NULL,
    scope_ref       uuid,                 -- patient_id or cohort id; null for global
    condition       jsonb NOT NULL,       -- condition tree over TYPED facts
    severity        alert_severity NOT NULL,
    sla_minutes     integer NOT NULL,
    pathway         text[] NOT NULL,      -- ordered escalation contacts
    -- true = evaluate SYNCHRONOUSLY mid-call on slot write. Red flags only (ES-03).
    hot             boolean NOT NULL DEFAULT false,
    -- content-library key for the verbatim script a hot hit plays; required
    -- iff hot=true, forbidden otherwise (see the CHECK constraint below).
    emergency_content_key text,
    authored_by_user_id uuid REFERENCES users(id),
    effective_from  timestamptz NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CHECK ((hot AND emergency_content_key IS NOT NULL) OR (NOT hot AND emergency_content_key IS NULL))
);
CREATE UNIQUE INDEX rule_versions_idx ON rule_versions (rule_id, version);

CREATE TABLE alerts (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id        uuid NOT NULL REFERENCES patients(id),
    rule_version_id   uuid NOT NULL REFERENCES rule_versions(id),
    severity          alert_severity NOT NULL,
    state             alert_state NOT NULL DEFAULT 'open',
    -- ES-05: the facts that produced this alert, frozen. Makes the decision
    -- explainable months later and replayable against any rule version.
    fact_snapshot     jsonb NOT NULL,
    triggered_by_call_id uuid REFERENCES call_attempts(id),
    sla_due_at        timestamptz NOT NULL,
    closed_by_user_id uuid REFERENCES users(id),   -- ES-07: closure needs a NAMED user
    closed_at         timestamptz,
    created_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX alerts_open_idx ON alerts (patient_id, state, severity) WHERE state <> 'closed';

CREATE TABLE alert_events (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    alert_id      uuid NOT NULL REFERENCES alerts(id),
    kind          text NOT NULL,          -- notified | delivered | acknowledged | actioned | escalated | closed
    actor_user_id uuid REFERENCES users(id),
    actor_caregiver_id uuid REFERENCES caregivers(id),
    note          text,                   -- DB-04: the action taken, retained in the record
    occurred_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE notifications (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    alert_id      uuid REFERENCES alerts(id),
    patient_id    uuid NOT NULL REFERENCES patients(id),
    recipient_caregiver_id uuid REFERENCES caregivers(id),
    recipient_user_id      uuid REFERENCES users(id),
    channel       text NOT NULL,          -- sms | whatsapp | voice | dashboard
    -- ES-04 / GV-02: what was actually sent, after filtering to consented categories.
    body          text NOT NULL,
    sent_at       timestamptz,
    delivered_at  timestamptz,
    acknowledged_at timestamptz,
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Progress — PR-01
-- ---------------------------------------------------------------------------

CREATE TABLE care_progress_daily (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id    uuid NOT NULL REFERENCES patients(id),
    on_date       date NOT NULL,
    score         numeric NOT NULL,
    components    jsonb NOT NULL,         -- per-component scores
    -- The weights IN FORCE when this was computed, so a historical score can
    -- always be explained even after the weights change.
    weights_used  jsonb NOT NULL,
    computed_at   timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX care_progress_daily_idx ON care_progress_daily (patient_id, on_date);

-- ---------------------------------------------------------------------------
-- Audit — GV-03..05
-- Append-only. The application role gets INSERT and SELECT only; no UPDATE,
-- no DELETE. Enforced by grants, not by convention.
-- ---------------------------------------------------------------------------

CREATE TABLE audit_log (
    id            bigserial,
    occurred_at   timestamptz NOT NULL DEFAULT now(),
    actor_kind    text NOT NULL,          -- user | system | patient | caregiver
    actor_id      uuid,
    patient_id    uuid,
    event_type    text NOT NULL,
    subject_table text,
    subject_id    uuid,
    before_value  jsonb,                  -- GV-04: previous and new values on config changes
    after_value   jsonb,
    content_version_id uuid,
    rule_version_id    uuid,
    PRIMARY KEY (id, occurred_at)
) PARTITION BY RANGE (occurred_at);

CREATE TABLE audit_log_default PARTITION OF audit_log DEFAULT;
-- Create monthly partitions ahead of time in a maintenance job.

CREATE INDEX audit_log_patient_idx ON audit_log (patient_id, occurred_at DESC);

-- REVOKE UPDATE, DELETE ON audit_log FROM app_role;   -- do this in the migration
