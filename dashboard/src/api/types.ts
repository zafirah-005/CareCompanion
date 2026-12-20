/**
 * TypeScript mirrors of the care-api Pydantic schemas the onboarding wizard
 * uses (packages/care-api/src/care_api/schemas/*.py). Only the fields the
 * wizard actually reads or sends — not a full 1:1 port of every schema.
 */

export type LanguageCode = "mr" | "hi" | "en";

export type ConsentPurpose =
  | "voice_contact"
  | "call_recording"
  | "data_processing"
  | "caregiver_disclosure";

export type ConsentState = "granted" | "withdrawn";

export type ProgrammeStatus = "draft" | "active" | "paused" | "completed" | "withdrawn";

// --------------------------------------------------------------------------
// Read models
// --------------------------------------------------------------------------

export interface Facility {
  id: string;
  name: string;
  created_at: string;
}

export interface Patient {
  id: string;
  facility_id: string;
  full_name: string;
  phone_e164: string;
  preferred_language: LanguageCode;
  diagnosis: string | null;
  created_at: string;
}

export interface CareProgramme {
  id: string;
  patient_id: string;
  status: ProgrammeStatus;
  starts_on: string;
  ends_on: string;
  activated_components: string[];
  activated_at: string | null;
  created_at: string;
}

export interface PatientOnboardingResult {
  patient: Patient;
  programme: CareProgramme;
}

export interface Medication {
  id: string;
  programme_id: string;
  name: string;
  form: string | null;
  created_at: string;
}

export interface MedicationSchedule {
  id: string;
  medication_id: string;
  quantity: string;
  times_of_day: string[];
  effective_from: string;
  effective_to: string | null;
  created_at: string;
}

export interface CareActivity {
  id: string;
  programme_id: string;
  kind: string;
  target: Record<string, unknown>;
  times_of_day: string[];
  created_at: string;
}

export interface VitalsConfig {
  id: string;
  programme_id: string;
  vital: string;
  unit: string;
  plausible_min: string;
  plausible_max: string;
  created_at: string;
}

export interface Appointment {
  id: string;
  programme_id: string;
  kind: string;
  scheduled_for: string;
  location: string | null;
  preparation: string | null;
  created_at: string;
}

export interface Caregiver {
  id: string;
  patient_id: string;
  full_name: string;
  relationship: string;
  phone_e164: string;
  preferred_language: LanguageCode | null;
  authorised_categories: string[];
  is_primary: boolean;
  created_at: string;
}

export interface Consent {
  id: string;
  patient_id: string;
  purpose: ConsentPurpose;
  state: ConsentState;
  notice_version: string;
  notice_language: LanguageCode;
  created_at: string;
}

/** Mirrors services.activation.ActivationReadiness exactly (ON-06). */
export interface ActivationReadiness {
  ready: boolean;
  has_activated_components: boolean;
  missing_care_plan_components: string[];
  contact_number_complete: boolean;
  missing_consent_purposes: ConsentPurpose[];
}

// --------------------------------------------------------------------------
// Create payloads — only required fields plus the ones the wizard sets;
// every field with a server-side default (see the schema modules) is safe
// to omit, InputModel(extra="forbid") only rejects *unknown* fields.
// --------------------------------------------------------------------------

export interface FacilityCreate {
  name: string;
}

export interface PatientOnboardingCreate {
  facility_id: string;
  full_name: string;
  phone_e164: string;
  preferred_language: LanguageCode;
  starts_on: string;
  ends_on: string;
  diagnosis?: string;
}

export interface MedicationCreate {
  programme_id: string;
  name: string;
  form?: string;
}

export interface MedicationScheduleCreate {
  medication_id: string;
  quantity: string;
  times_of_day: string[];
  effective_from: string;
}

export interface CareActivityCreate {
  programme_id: string;
  kind: "meal" | "hydration" | "activity" | "physiotherapy";
  target: Record<string, unknown>;
  times_of_day?: string[];
}

export interface VitalsConfigCreate {
  programme_id: string;
  vital: string;
  unit: string;
  plausible_min: number;
  plausible_max: number;
}

export interface AppointmentCreate {
  programme_id: string;
  kind: "doctor" | "lab" | "therapy" | "follow_up";
  scheduled_for: string;
  location?: string;
  preparation?: string;
}

export interface CaregiverCreate {
  patient_id: string;
  full_name: string;
  relationship: string;
  phone_e164: string;
  preferred_language?: LanguageCode;
  authorised_categories: string[];
  is_primary: boolean;
}

export interface ConsentCreate {
  patient_id: string;
  purpose: ConsentPurpose;
  state: ConsentState;
  notice_version: string;
  notice_language: LanguageCode;
}

export interface SetActivatedComponentsRequest {
  components: string[];
}

// --------------------------------------------------------------------------
// Shared primitives used by both the rules builder and the dashboard below —
// mirrored by value from db/enums.py and rules_engine.conditions.
// --------------------------------------------------------------------------

export type AlertSeverity = "critical" | "high" | "medium" | "info";

/** db/enums.py::CaptureState — a missing value is never "normal" (VT-05/CI-04). */
export type CaptureState = "value" | "refused" | "not_captured";

/** db/enums.py::SymptomTrend */
export type SymptomTrend = "improved" | "unchanged" | "worsened" | "new" | "unknown";

// --------------------------------------------------------------------------
// Rules (packages/care-api/src/care_api/schemas/rules.py) — the clinician
// rule builder. Clinicians never see JSON: the wire shape here is the flat
// form shape (ConditionSet), never the engine's condition-tree dict.
// --------------------------------------------------------------------------

export type RuleScopeKind = "global" | "patient";

/** rules_engine.conditions.ConditionOp, mirrored by value (schemas/rules.py:44-48). */
export type ConditionOp = "eq" | "ne" | "lt" | "lte" | "gt" | "gte" | "in";

export type FactValueKind = "number" | "capture_state" | "trend" | "bool";

export type PathwayRole = "caregiver" | "treating_doctor";

export interface ConditionRow {
  fact: string;
  op: ConditionOp;
  value: number | string | boolean | string[];
  negate: boolean;
}

export interface ConditionSet {
  join: "all_of" | "any_of";
  rows: ConditionRow[];
}

export interface RuleVersionFormCreate {
  rule_key: string;
  scope_kind: RuleScopeKind;
  scope_ref?: string;
  conditions: ConditionSet;
  severity: AlertSeverity;
  sla_minutes: number;
  pathway: string[];
  hot: boolean;
  emergency_content_key?: string;
}

export interface RuleVersionSummary {
  id: string;
  rule_key: string;
  version: number;
  scope_kind: RuleScopeKind;
  scope_ref: string | null;
  condition: Record<string, unknown>;
  severity: AlertSeverity;
  sla_minutes: number;
  pathway: string[];
  hot: boolean;
  emergency_content_key: string | null;
  authored_by_user_id: string | null;
  effective_from: string;
  created_at: string;
}

export interface RuleSummaryRead {
  rule_key: string;
  latest_version: RuleVersionSummary;
  version_count: number;
}

export interface FactCatalogEntry {
  path: string;
  label: string;
  value_kind: FactValueKind;
  group: "symptoms" | "vitals" | "adherence" | "contact" | "progress";
  available: boolean;
}

export interface FactCatalog {
  entries: FactCatalogEntry[];
}

export interface RulePreviewRequest {
  scope_kind: RuleScopeKind;
  scope_ref?: string;
  conditions: ConditionSet;
}

export interface PatientPreviewMatch {
  patient_id: string;
  patient_name: string;
  fact_snapshot: Record<string, unknown>;
}

export interface RulePreviewResult {
  candidate_count: number;
  matches: PatientPreviewMatch[];
}

// --------------------------------------------------------------------------
// Dashboard (packages/care-api/src/care_api/schemas/dashboard.py,
// schemas/users.py, and the AlertActionKind/AlertActionCreate/AlertCloseCreate/
// AlertRead/AlertEventRead additions in schemas/events.py) — the care-team
// dashboard's patient list, priority ranking, consolidated patient view and
// alert actioning (Phase 4 §3/§4). Field names/types are copied straight from
// those schemas, not guessed.
// --------------------------------------------------------------------------

/** db/enums.py::AlertState */
export type AlertState = "open" | "acknowledged" | "actioned" | "closed";

/** db/enums.py::CallDisposition */
export type CallDisposition =
  | "completed"
  | "partial"
  | "no_answer"
  | "busy"
  | "unreachable"
  | "wrong_person"
  | "declined"
  | "disconnected"
  | "skipped_dnd"
  | "skipped_no_consent"
  | "skipped_deferred";

/** db/enums.py::AppointmentState */
export type AppointmentState =
  | "scheduled"
  | "confirmed"
  | "declined"
  | "uncertain"
  | "attended"
  | "missed"
  | "reschedule_requested";

/** schemas/events.py::AlertActionKind — what a care-team member did about an alert. */
export type AlertActionKind =
  | "called_caregiver"
  | "escalated_to_doctor"
  | "no_action_needed"
  | "other";

/** schemas/events.py::AlertActionCreate — POST /alerts/{id}/actions body. */
export interface AlertActionCreate {
  action: AlertActionKind;
  note?: string;
}

/** schemas/events.py::AlertCloseCreate — POST /alerts/{id}/close body. */
export interface AlertCloseCreate {
  note?: string;
}

/** schemas/events.py::AlertRead */
export interface AlertRead {
  id: string;
  patient_id: string;
  rule_version_id: string;
  severity: AlertSeverity;
  state: AlertState;
  fact_snapshot: Record<string, unknown>;
  triggered_by_call_id: string | null;
  sla_due_at: string;
  closed_by_user_id: string | null;
  closed_at: string | null;
  created_at: string;
}

/** schemas/events.py::AlertEventRead */
export interface AlertEventRead {
  id: string;
  alert_id: string;
  kind: string;
  actor_user_id: string | null;
  actor_caregiver_id: string | null;
  note: string | null;
  occurred_at: string;
}

/** schemas/dashboard.py::AlertWithReasonRead — AlertRead plus the rule's key
 * and this alert's own event history. */
export interface AlertWithReasonRead extends AlertRead {
  rule_key: string;
  /** Plain-words explanation of which rule fired and why (the server writes it). */
  reason: string;
  events: AlertEventRead[];
}

/** schemas/events.py::CallTurnRead */
export interface CallTurnRead {
  id: string;
  call_id: string;
  sequence: number;
  node_id: string;
  slot: string | null;
  prompt_content_id: string | null;
  prompt_content_version: number | null;
  raw_asr: string | null;
  /** Any JSON value: a yes/no slot is saved as true/false, a number slot as a number. */
  normalised_value: unknown;
  asr_confidence: string | null;
  reask_count: number;
  capture: CaptureState;
  occurred_at: string;
}

/** schemas/dashboard.py::CallHistoryEntryRead — one call_attempts row plus its
 * call_turns; this IS the MVP transcript (transcript_uri is a separate,
 * currently-unpopulated blob reference — not built against here). */
export interface CallHistoryEntryRead {
  id: string;
  purpose: string;
  disposition: CallDisposition | null;
  started_at: string | null;
  ended_at: string | null;
  language_used: LanguageCode | null;
  turns: CallTurnRead[];
}

/** schemas/events.py::SymptomReportRead */
export interface SymptomReportRead {
  id: string;
  patient_id: string;
  symptom: string;
  is_configured: boolean;
  capture: CaptureState;
  severity: number | null;
  trend: SymptomTrend;
  verbatim: string | null;
  reported_on: string;
  call_id: string | null;
  created_at: string;
}

/** schemas/events.py::VitalReadingRead */
export interface VitalReadingRead {
  id: string;
  patient_id: string;
  vital: string;
  capture: CaptureState;
  value: string | null;
  confirmed_by_readback: boolean;
  reported_at: string;
  call_id: string | null;
  created_at: string;
}

/** schemas/care_plan.py::MedicationRead, reused (not duplicated) by
 * schemas/dashboard.py::MedicationWithSchedulesRead. */
export interface MedicationDetailRead {
  id: string;
  programme_id: string;
  name: string;
  spoken_names: Record<string, unknown>;
  form: string | null;
  created_at: string;
}

/** schemas/care_plan.py::MedicationScheduleRead */
export interface MedicationScheduleDetailRead {
  id: string;
  medication_id: string;
  quantity: string;
  times_of_day: string[];
  deferral_window_minutes: number;
  max_deferrals: number;
  effective_from: string;
  effective_to: string | null;
  created_at: string;
}

/** schemas/dashboard.py::MedicationWithSchedulesRead */
export interface MedicationWithSchedulesRead {
  medication: MedicationDetailRead;
  schedules: MedicationScheduleDetailRead[];
}

/** schemas/care_plan.py::CareActivityRead */
export interface CareActivityDetailRead {
  id: string;
  programme_id: string;
  kind: string;
  target: Record<string, unknown>;
  times_of_day: string[];
  created_at: string;
}

/** schemas/care_plan.py::VitalsConfigRead */
export interface VitalsConfigDetailRead {
  id: string;
  programme_id: string;
  vital: string;
  unit: string;
  plausible_min: string;
  plausible_max: string;
  set_by_user_id: string | null;
  created_at: string;
}

/** schemas/dashboard.py::CarePlanRead */
export interface CarePlanRead {
  medications: MedicationWithSchedulesRead[];
  care_activities: CareActivityDetailRead[];
  vitals_config: VitalsConfigDetailRead[];
}

/** schemas/dashboard.py::UpcomingAppointmentRead — a plain alias for
 * schemas/care_plan.py::AppointmentRead server-side; mirrored here in full
 * since the onboarding-facing `Appointment` type above omits fields
 * (lead_time_hours, state) this view needs. */
export interface UpcomingAppointmentRead {
  id: string;
  programme_id: string;
  kind: string;
  scheduled_for: string;
  location: string | null;
  preparation: string | null;
  lead_time_hours: number;
  state: AppointmentState;
  created_at: string;
}

/** schemas/dashboard.py::AdherenceRead — mirrors services.adherence.AdherenceResult. */
export interface AdherenceRead {
  scheduled: number;
  taken: number;
  missed: number;
  pending: number;
  deferred: number;
  adherence_ratio: string | null;
}

/** schemas/dashboard.py::PatientSummaryRead — GET /dashboard/patients row. */
export interface PatientSummaryRead {
  patient_id: string;
  full_name: string;
  adherence_ratio: string | null;
  missed_count_7d: number;
  open_alert_count: number;
  highest_open_alert_severity: AlertSeverity | null;
  symptom_trend_summary: string | null;
  next_appointment_at: string | null;
}

/** schemas/dashboard.py::PriorityPatientRead — GET /dashboard/priority row.
 * `reasons` are already-formatted strings (services.dashboard._reason) —
 * render them verbatim, never re-derive them from fact_snapshot client-side. */
export interface PriorityPatientRead {
  patient_id: string;
  full_name: string;
  rank: number;
  reasons: string[];
  highest_severity: AlertSeverity;
  open_alert_count: number;
  oldest_open_alert_age_minutes: number;
}

/** schemas/dashboard.py::PatientDetailRead — GET /dashboard/patients/{id}. */
export interface PatientDetailRead {
  patient_id: string;
  full_name: string;
  preferred_language: LanguageCode;
  diagnosis: string | null;
  discharged_on: string | null;
  care_plan: CarePlanRead;
  call_history: CallHistoryEntryRead[];
  symptom_timeline: SymptomReportRead[];
  vitals: VitalReadingRead[];
  adherence: AdherenceRead;
  alerts: AlertWithReasonRead[];
  upcoming_appointments: UpcomingAppointmentRead[];
}

/** schemas/users.py::UserRead — feeds the dev-only "acting as" picker. */
export interface UserRead {
  id: string;
  full_name: string;
  role: string;
}

// --------------------------------------------------------------------------
// PR-01: progress and reporting — the 7-day trend view, the 30-day recovery
// journey, and decline-pattern surfacing (schemas/dashboard.py additions).
// --------------------------------------------------------------------------

/** schemas/dashboard.py::CareProgressDailyRead — one care_progress_daily row. */
export interface CareProgressDailyRead {
  on_date: string;
  score: string;
  components: Record<string, unknown>;
  weights_used: Record<string, unknown>;
  computed_at: string;
}

/** schemas/dashboard.py::ProgressTrendRead — GET /dashboard/patients/{id}/progress. */
export interface ProgressTrendRead {
  daily: CareProgressDailyRead[];
  latest_score: string | null;
  trend_7d: string | null;
  trend_30d: string | null;
}

/** schemas/dashboard.py::DecliningPatientRead — GET /dashboard/decline-review row.
 * Ordered by `trend_7d` ascending (most declining first) server-side — a
 * sort for clinical review, never a fired alert (CLAUDE.md). */
export interface DecliningPatientRead {
  patient_id: string;
  full_name: string;
  latest_score: string | null;
  trend_7d: string | null;
  trend_30d: string | null;
}

// --------------------------------------------------------------------------
// Calling a patient (dev-only calling through voice-runner)
// --------------------------------------------------------------------------

/** schemas/calls.py::CallAnswerRead — one answer, as saved when it was said. */
export interface CallAnswerRead {
  symptom: string;
  capture: CaptureState;
  severity: number | null;
}

/** schemas/calls.py::CallStatusRead — POST/GET /patients/{id}/calls[/{call_id}]. */
export interface CallStatusRead {
  call_id: string;
  patient_id: string;
  /** "calling" until the call has ended, then its disposition (completed, no_answer, ...). */
  status: string;
  started_at: string | null;
  ended_at: string | null;
  answers: CallAnswerRead[];
}

/** schemas/call_schedule.py::CallScheduleRead — GET /patients/{id}/call-schedule. */
export interface CallScheduleRead {
  patient_id: string;
  enabled: boolean;
  /** India local time, "HH:MM:SS", or null when no time is set. */
  daily_time: string | null;
  /** A pending one-shot "call in 1 minute", if any. */
  once_at: string | null;
  /** When the next call is due; null when nothing is scheduled. */
  next_call_at: string | null;
  /** Calls the scheduler has tried to start today, toward the daily cap. */
  attempts_today: number;
  max_attempts_per_day: number;
  last_attempt_at: string | null;
  /** Why the last attempt did or did not go. */
  last_message: string | null;
}

/** schemas/calls.py::RecentCallRead — GET /patients/{id}/calls, newest first. */
export interface RecentCallRead {
  call_id: string;
  /** started_at once the call has started, else when it was dialled. */
  placed_at: string;
  ended_at: string | null;
  /** "calling" until the call has ended, then its disposition (completed, partial, disconnected, ...). */
  status: string;
  language: LanguageCode | null;
  answers: CallAnswerRead[];
}
