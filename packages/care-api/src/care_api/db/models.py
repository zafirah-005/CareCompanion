"""SQLAlchemy 2.0 ORM models — a faithful mirror of ``db/schema.sql``.

The first Alembic migration (``migrations/versions/0001_initial_schema.py``) is the
source of truth for the live database. This module must stay in lock-step with it;
``tests/test_migration.py`` reflects a migrated database and asserts they agree.

No ``relationship()`` declarations yet — Phase 1.3 adds them as the service layer
needs them. This module is columns, keys, and the indexes named in the schema.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    Time,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, CITEXT, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from care_api.db.base import Base
from care_api.db.enums import (
    AlertSeverity,
    AlertState,
    AppointmentState,
    CallDirection,
    CallDisposition,
    CaptureState,
    ConsentPurpose,
    ConsentState,
    ContentApprovalState,
    DoseState,
    LanguageCode,
    ProgrammeStatus,
    RuleScopeKind,
    SymptomTrend,
    pg_enum,
)

# --------------------------------------------------------------------------- #
# Column helpers. Return Any so the per-attribute ``Mapped[...]`` annotation
# stays the single declared type (SQLAlchemy reads that annotation at runtime).
# --------------------------------------------------------------------------- #


def _uuid_pk() -> Any:
    return mapped_column(Uuid, primary_key=True, server_default=text("gen_random_uuid()"))


def _created_at() -> Any:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


def _ts(*, nullable: bool = True) -> Any:
    return mapped_column(DateTime(timezone=True), nullable=nullable)


def _empty_text_array() -> Any:
    return mapped_column(ARRAY(Text()), nullable=False, server_default=text("'{}'::text[]"))


def _empty_jsonb() -> Any:
    return mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))


# --------------------------------------------------------------------------- #
# People
# --------------------------------------------------------------------------- #


class Facility(Base):
    __tablename__ = "facilities"

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime.datetime] = _created_at()


class User(Base):
    """Care-team members, not patients. DB-05: RLS policies (Phase 4) scope by facility_id."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = _uuid_pk()
    facility_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("facilities.id"), nullable=False)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str | None] = mapped_column(CITEXT)
    role: Mapped[str] = mapped_column(Text, nullable=False)  # clinician | nurse | care_coordinator | admin
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime.datetime] = _created_at()


class Patient(Base):
    __tablename__ = "patients"
    __table_args__ = (
        # CV-01 resolves an inbound number to exactly one patient.
        Index("patients_phone_active_idx", "phone_e164", unique=True),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    facility_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("facilities.id"), nullable=False)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    date_of_birth: Mapped[datetime.date | None] = mapped_column(Date)
    phone_e164: Mapped[str] = mapped_column(Text, nullable=False)
    preferred_language: Mapped[LanguageCode] = mapped_column(
        pg_enum(LanguageCode, "language_code"), nullable=False
    )
    diagnosis: Mapped[str | None] = mapped_column(Text)
    discharged_on: Mapped[datetime.date | None] = mapped_column(Date)
    treating_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime.datetime] = _created_at()


class Caregiver(Base):
    __tablename__ = "caregivers"

    id: Mapped[uuid.UUID] = _uuid_pk()
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id"), nullable=False)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    relationship: Mapped[str] = mapped_column(Text, nullable=False)
    phone_e164: Mapped[str] = mapped_column(Text, nullable=False)
    preferred_language: Mapped[LanguageCode | None] = mapped_column(pg_enum(LanguageCode, "language_code"))
    # GV-02: exactly what this individual may receive, e.g.
    # ['medication_adherence', 'appointments', 'alerts'] — never assume "all".
    authorised_categories: Mapped[list[str]] = _empty_text_array()
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime.datetime] = _created_at()


# --------------------------------------------------------------------------- #
# Consent — ON-04, PL-03, PL-04
# Exactly one row per PURPOSE, each independently withdrawable. The row is
# UPDATED in place as consent transitions (grant -> withdraw -> re-grant); it
# holds CURRENT state, not history. The historical trail lives in audit_log
# (GV-04: before/after on every change) — the append-only record is there, not
# here, so a plain unique index on (patient_id, purpose) is correct.
# --------------------------------------------------------------------------- #


class Consent(Base):
    __tablename__ = "consents"
    __table_args__ = (Index("consents_current_idx", "patient_id", "purpose", unique=True),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id"), nullable=False)
    purpose: Mapped[ConsentPurpose] = mapped_column(
        pg_enum(ConsentPurpose, "consent_purpose"), nullable=False
    )
    state: Mapped[ConsentState] = mapped_column(pg_enum(ConsentState, "consent_state"), nullable=False)
    granted_at: Mapped[datetime.datetime | None] = _ts()
    withdrawn_at: Mapped[datetime.datetime | None] = _ts()
    # DPDP: keep evidence of the exact notice text/language shown at capture.
    notice_version: Mapped[str] = mapped_column(Text, nullable=False)
    notice_language: Mapped[LanguageCode] = mapped_column(
        pg_enum(LanguageCode, "language_code"), nullable=False
    )
    captured_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime.datetime] = _created_at()


# --------------------------------------------------------------------------- #
# Care plan
# --------------------------------------------------------------------------- #


class CareProgramme(Base):
    """ON-06: activation is blocked until care plan, phone and consent are complete.

    Enforced in the service layer (Phase 1.3) and asserted in a test there.
    """

    __tablename__ = "care_programmes"

    id: Mapped[uuid.UUID] = _uuid_pk()
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id"), nullable=False)
    status: Mapped[ProgrammeStatus] = mapped_column(
        pg_enum(ProgrammeStatus, "programme_status"), nullable=False, server_default=text("'draft'")
    )
    starts_on: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    # ON-05: call windows, check-in times, retry rules, DND hours.
    call_config: Mapped[dict[str, Any]] = _empty_jsonb()
    # LS-06 / PR-01: which components are activated, and their progress weights.
    activated_components: Mapped[list[str]] = _empty_text_array()
    progress_weights: Mapped[dict[str, Any]] = _empty_jsonb()
    activated_at: Mapped[datetime.datetime | None] = _ts()
    completed_at: Mapped[datetime.datetime | None] = _ts()
    # 4.3: a distinct terminal timestamp from completed_at — a programme that
    # stopped because consent was withdrawn is not the same event as one that
    # ran its full course, even though both end scheduling the same way.
    withdrawn_at: Mapped[datetime.datetime | None] = _ts()
    created_at: Mapped[datetime.datetime] = _created_at()


class Medication(Base):
    __tablename__ = "medications"

    id: Mapped[uuid.UUID] = _uuid_pk()
    programme_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("care_programmes.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)  # as prescribed, English
    # Spoken forms per language: TTS output and ASR vocabulary biasing.
    spoken_names: Mapped[dict[str, Any]] = _empty_jsonb()
    form: Mapped[str | None] = mapped_column(Text)  # tablet | syrup | injection | ...
    created_at: Mapped[datetime.datetime] = _created_at()


class MedicationSchedule(Base):
    """MD-09: EFFECTIVE-DATED. A prescription change writes a NEW row from its
    effective date; historical dose_events keep pointing at the schedule in force,
    so adherence history survives prescription changes intact.
    """

    __tablename__ = "medication_schedules"

    id: Mapped[uuid.UUID] = _uuid_pk()
    medication_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("medications.id"), nullable=False)
    quantity: Mapped[str] = mapped_column(Text, nullable=False)  # "1 tablet" — as prescribed, never computed
    times_of_day: Mapped[list[datetime.time]] = mapped_column(ARRAY(Time()), nullable=False)
    # MD-04: maximum a dose may be deferred by. Clinical, not arbitrary.
    deferral_window_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("60")
    )
    max_deferrals: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("2"))
    effective_from: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[datetime.date | None] = mapped_column(Date)  # null = current
    created_at: Mapped[datetime.datetime] = _created_at()


class DoseEvent(Base):
    """MD-10: one row per SCHEDULED DOSE, created ahead of time by the scheduler.
    Adherence is then a count over a window — no recomputation, no ambiguity.
    """

    __tablename__ = "dose_events"
    __table_args__ = (Index("dose_events_patient_time_idx", "patient_id", "scheduled_for"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id"), nullable=False)
    schedule_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("medication_schedules.id"), nullable=False
    )
    scheduled_for: Mapped[datetime.datetime] = _ts(nullable=False)
    state: Mapped[DoseState] = mapped_column(
        pg_enum(DoseState, "dose_state"), nullable=False, server_default=text("'pending'")
    )
    confirmed_at: Mapped[datetime.datetime | None] = _ts()
    deferral_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    reason: Mapped[str | None] = mapped_column(Text)  # MD-03, patient's stated reason
    call_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("call_attempts.id"))
    created_at: Mapped[datetime.datetime] = _created_at()


class CareActivity(Base):
    """LS-01..05: meals, hydration, walking, physio."""

    __tablename__ = "care_activities"

    id: Mapped[uuid.UUID] = _uuid_pk()
    programme_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("care_programmes.id"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)  # meal | hydration | activity | physiotherapy
    target: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)  # shape depends on kind
    times_of_day: Mapped[list[datetime.time]] = mapped_column(
        ARRAY(Time()), nullable=False, server_default=text("'{}'::time[]")
    )
    created_at: Mapped[datetime.datetime] = _created_at()


class ActivityEvent(Base):
    __tablename__ = "activity_events"

    id: Mapped[uuid.UUID] = _uuid_pk()
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id"), nullable=False)
    activity_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("care_activities.id"), nullable=False)
    occurred_on: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    completed: Mapped[bool | None] = mapped_column(Boolean)
    capture: Mapped[CaptureState] = mapped_column(
        pg_enum(CaptureState, "capture_state"),
        nullable=False,
        server_default=text("'not_captured'"),
    )
    detail: Mapped[dict[str, Any]] = _empty_jsonb()  # LS-05: pain or difficulty reported
    call_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("call_attempts.id"))
    created_at: Mapped[datetime.datetime] = _created_at()


class VitalsConfig(Base):
    """VT-03: thresholds are per-patient, set by a clinician. Never a global default
    masquerading as a clinical decision.
    """

    __tablename__ = "vitals_config"

    id: Mapped[uuid.UUID] = _uuid_pk()
    programme_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("care_programmes.id"), nullable=False)
    vital: Mapped[str] = mapped_column(Text, nullable=False)
    unit: Mapped[str] = mapped_column(Text, nullable=False)
    # VT-02: outside [min, max] we RE-ASK, never record or escalate.
    plausible_min: Mapped[Decimal] = mapped_column(Numeric, nullable=False)
    plausible_max: Mapped[Decimal] = mapped_column(Numeric, nullable=False)
    set_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime.datetime] = _created_at()


class VitalReading(Base):
    __tablename__ = "vital_readings"
    __table_args__ = (
        Index("vital_readings_patient_idx", "patient_id", "vital", text("reported_at DESC")),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id"), nullable=False)
    vital: Mapped[str] = mapped_column(Text, nullable=False)
    # VT-05: three-state. A missing vital is NEVER normal. Branch on `capture`,
    # never on `value IS NULL`.
    capture: Mapped[CaptureState] = mapped_column(pg_enum(CaptureState, "capture_state"), nullable=False)
    value: Mapped[Decimal | None] = mapped_column(Numeric)
    confirmed_by_readback: Mapped[bool] = mapped_column(  # VT-01
        Boolean, nullable=False, server_default=text("false")
    )
    reported_at: Mapped[datetime.datetime] = _ts(nullable=False)
    call_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("call_attempts.id"))
    created_at: Mapped[datetime.datetime] = _created_at()


class Appointment(Base):
    __tablename__ = "appointments"

    id: Mapped[uuid.UUID] = _uuid_pk()
    programme_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("care_programmes.id"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)  # doctor | lab | therapy | follow_up
    scheduled_for: Mapped[datetime.datetime] = _ts(nullable=False)
    location: Mapped[str | None] = mapped_column(Text)
    preparation: Mapped[str | None] = mapped_column(Text)  # AP-01: fasting, bring reports, etc.
    lead_time_hours: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("24"))
    state: Mapped[AppointmentState] = mapped_column(
        pg_enum(AppointmentState, "appointment_state"),
        nullable=False,
        server_default=text("'scheduled'"),
    )
    created_at: Mapped[datetime.datetime] = _created_at()


# --------------------------------------------------------------------------- #
# Symptoms
# --------------------------------------------------------------------------- #


class SymptomsConfig(Base):
    __tablename__ = "symptoms_config"

    id: Mapped[uuid.UUID] = _uuid_pk()
    programme_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("care_programmes.id"), nullable=False)
    symptom: Mapped[str] = mapped_column(Text, nullable=False)
    scale: Mapped[str] = mapped_column(Text, nullable=False)  # approved severity scale id, from content library
    ask_order: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime.datetime] = _created_at()


class SymptomReport(Base):
    """CI-04: structured classification AND verbatim text side by side, so a symptom
    outside the configured set is captured without being forced into a taxonomy.
    """

    __tablename__ = "symptom_reports"
    __table_args__ = (
        Index("symptom_reports_patient_idx", "patient_id", "symptom", text("reported_on DESC")),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id"), nullable=False)
    symptom: Mapped[str] = mapped_column(Text, nullable=False)
    is_configured: Mapped[bool] = mapped_column(Boolean, nullable=False)  # false = newly reported
    capture: Mapped[CaptureState] = mapped_column(pg_enum(CaptureState, "capture_state"), nullable=False)
    severity: Mapped[int | None] = mapped_column(Integer)
    # CI-03: computed deterministically, never a model judgement.
    trend: Mapped[SymptomTrend] = mapped_column(
        pg_enum(SymptomTrend, "symptom_trend"), nullable=False, server_default=text("'unknown'")
    )
    verbatim: Mapped[str | None] = mapped_column(Text)  # what the patient actually said
    reported_on: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    call_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("call_attempts.id"))
    created_at: Mapped[datetime.datetime] = _created_at()


# --------------------------------------------------------------------------- #
# Calls
# --------------------------------------------------------------------------- #


class CallAttempt(Base):
    __tablename__ = "call_attempts"
    __table_args__ = (Index("call_attempts_patient_idx", "patient_id", text("created_at DESC")),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id"), nullable=False)
    programme_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("care_programmes.id"), nullable=False)
    direction: Mapped[CallDirection] = mapped_column(pg_enum(CallDirection, "call_direction"), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)  # morning_checkin | medication | ...
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    carrier_call_id: Mapped[str | None] = mapped_column(Text)
    # CM-07: EVERY attempt gets a disposition, including ones we chose not to place.
    disposition: Mapped[CallDisposition | None] = mapped_column(pg_enum(CallDisposition, "call_disposition"))
    answered_by_patient: Mapped[bool | None] = mapped_column(Boolean)  # CV-09
    language_used: Mapped[LanguageCode | None] = mapped_column(pg_enum(LanguageCode, "language_code"))
    started_at: Mapped[datetime.datetime | None] = _ts()
    ended_at: Mapped[datetime.datetime | None] = _ts()
    recording_uri: Mapped[str | None] = mapped_column(Text)  # object-lock storage, CV-08
    transcript_uri: Mapped[str | None] = mapped_column(Text)
    resumed_from_node: Mapped[str | None] = mapped_column(Text)  # CM-05
    created_at: Mapped[datetime.datetime] = _created_at()


class CallSchedule(Base):
    """Dev-only call scheduler: when to ring one patient (``scheduler.dev_caller``).

    A lightweight stand-in for the Temporal programme schedule, so a demo can ring
    an allowlisted phone at a set time. Off by default (``enabled`` false, no time).
    ``attempts_today`` counts start-call requests on ``attempts_date`` (an India
    calendar day) toward the per-day cap; it is written *before* the request is
    made, so the cap holds even if the scheduler dies mid-request.
    """

    __tablename__ = "call_schedules"
    __table_args__ = (Index("call_schedules_patient_idx", "patient_id", unique=True),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id"), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    daily_time: Mapped[datetime.time | None] = mapped_column(Time)  # India local time
    once_at: Mapped[datetime.datetime | None] = _ts()  # one-shot "call in 1 minute"
    attempts_date: Mapped[datetime.date | None] = mapped_column(Date)
    attempts_today: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    last_attempt_at: Mapped[datetime.datetime | None] = _ts()
    last_message: Mapped[str | None] = mapped_column(Text)  # why the last attempt did or did not go
    created_at: Mapped[datetime.datetime] = _created_at()
    updated_at: Mapped[datetime.datetime] = _created_at()


class CallTurn(Base):
    """Written DURING the call, not at hang-up. This is what makes resumption
    (CM-05) and the low-confidence review queue possible.
    """

    __tablename__ = "call_turns"
    __table_args__ = (Index("call_turns_seq_idx", "call_id", "sequence", unique=True),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    call_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("call_attempts.id"), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    node_id: Mapped[str] = mapped_column(Text, nullable=False)  # dialogue graph node
    slot: Mapped[str | None] = mapped_column(Text)
    # Loose reference (no FK) to the approved content item spoken here.
    prompt_content_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    prompt_content_version: Mapped[int | None] = mapped_column(Integer)  # KQ-04
    raw_asr: Mapped[str | None] = mapped_column(Text)
    normalised_value: Mapped[Any | None] = mapped_column(JSONB)  # any JSON slot value
    asr_confidence: Mapped[Decimal | None] = mapped_column(Numeric)
    reask_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    capture: Mapped[CaptureState] = mapped_column(
        pg_enum(CaptureState, "capture_state"),
        nullable=False,
        server_default=text("'not_captured'"),
    )
    occurred_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


# --------------------------------------------------------------------------- #
# Content library — KQ-01..05
# --------------------------------------------------------------------------- #


class ContentItem(Base):
    __tablename__ = "content_items"

    id: Mapped[uuid.UUID] = _uuid_pk()
    key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)  # 'emergency.chest_pain'
    kind: Mapped[str] = mapped_column(Text, nullable=False)  # question | reminder | answer | script
    created_at: Mapped[datetime.datetime] = _created_at()


class ContentVersion(Base):
    """Draft until a clinician approves it; approved rows are permanently
    frozen (0002's ``content_versions_no_update_once_approved`` trigger) — a
    change to approved wording always creates a new version instead."""

    __tablename__ = "content_versions"
    __table_args__ = (
        Index("content_versions_idx", "content_id", "version", "language", unique=True),
        # `name=` is the naming-convention TOKEN, not the final name — Base's
        # "ck": "ck_%(table_name)s_%(constraint_name)s" convention (db/base.py)
        # prefixes this to `ck_content_versions_approved_requires_by_and_at`,
        # matching 0002's `op.create_check_constraint` literal name exactly.
        CheckConstraint(
            "approval_state != 'approved' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)",
            name="approved_requires_by_and_at",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    content_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("content_items.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    language: Mapped[LanguageCode] = mapped_column(pg_enum(LanguageCode, "language_code"), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    variables: Mapped[list[str]] = _empty_text_array()  # the ONLY variables the model may fill
    approval_state: Mapped[ContentApprovalState] = mapped_column(
        pg_enum(ContentApprovalState, "content_approval_state"),
        nullable=False,
        server_default=text("'draft'::content_approval_state"),
    )
    approved_by: Mapped[str | None] = mapped_column(Text)  # named clinician; required iff approved
    approved_at: Mapped[datetime.datetime | None] = _ts()
    created_at: Mapped[datetime.datetime] = _created_at()


class ContentAudio(Base):
    """The pre-rendered TTS cache: one row per (content_version, voice),
    rendered at publish time for variable-free content only — a templated
    utterance is synthesized live, after substitution, not cached here."""

    __tablename__ = "content_audio"
    __table_args__ = (Index("content_audio_idx", "content_version_id", "voice", unique=True),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    content_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("content_versions.id"), nullable=False
    )
    voice: Mapped[str] = mapped_column(Text, nullable=False)
    audio_uri: Mapped[str] = mapped_column(Text, nullable=False)
    rendered_at: Mapped[datetime.datetime] = _created_at()


class ContentGap(Base):
    """KQ-05: every declined answer, with the question asked, for content-gap analysis."""

    __tablename__ = "content_gaps"

    id: Mapped[uuid.UUID] = _uuid_pk()
    patient_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("patients.id"))
    call_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("call_attempts.id"))
    question_verbatim: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[LanguageCode] = mapped_column(pg_enum(LanguageCode, "language_code"), nullable=False)
    routed_to: Mapped[str | None] = mapped_column(Text)  # clinician | care_team | none
    created_at: Mapped[datetime.datetime] = _created_at()


# --------------------------------------------------------------------------- #
# Rules and alerts — ES-01..08
# --------------------------------------------------------------------------- #


class Rule(Base):
    __tablename__ = "rules"

    id: Mapped[uuid.UUID] = _uuid_pk()
    # rules-engine keys a rule by this value (its rule_id: str) — must be unique.
    key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    created_at: Mapped[datetime.datetime] = _created_at()


class RuleVersion(Base):
    __tablename__ = "rule_versions"
    __table_args__ = (
        Index("rule_versions_idx", "rule_id", "version", unique=True),
        # ES-03: an in-call red-flag rule must declare which approved script to
        # play; a non-hot rule (evaluated only in the post-call pass) has none.
        CheckConstraint(
            "(hot AND emergency_content_key IS NOT NULL) "
            "OR (NOT hot AND emergency_content_key IS NULL)",
            name="hot_requires_emergency_content_key",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    rule_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rules.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    scope_kind: Mapped[RuleScopeKind] = mapped_column(pg_enum(RuleScopeKind, "rule_scope_kind"), nullable=False)
    scope_ref: Mapped[uuid.UUID | None] = mapped_column(Uuid)  # patient_id or cohort id; null = global
    condition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)  # condition tree over TYPED facts
    severity: Mapped[AlertSeverity] = mapped_column(pg_enum(AlertSeverity, "alert_severity"), nullable=False)
    sla_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    pathway: Mapped[list[str]] = mapped_column(ARRAY(Text()), nullable=False)  # ordered escalation contacts
    # ES-03: true = evaluate SYNCHRONOUSLY mid-call on slot write. Red flags only.
    hot: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    # Content-library key for the verbatim emergency script a hot hit plays.
    # Required iff hot=true (see the CheckConstraint above) — which script to
    # play is authored on the rule, never guessed by voice-runner.
    emergency_content_key: Mapped[str | None] = mapped_column(Text)
    authored_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    effective_from: Mapped[datetime.datetime] = _ts(nullable=False)
    created_at: Mapped[datetime.datetime] = _created_at()


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        Index(
            "alerts_open_idx",
            "patient_id",
            "state",
            "severity",
            postgresql_where=text("state <> 'closed'"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id"), nullable=False)
    rule_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rule_versions.id"), nullable=False)
    severity: Mapped[AlertSeverity] = mapped_column(pg_enum(AlertSeverity, "alert_severity"), nullable=False)
    state: Mapped[AlertState] = mapped_column(
        pg_enum(AlertState, "alert_state"), nullable=False, server_default=text("'open'")
    )
    # ES-05: the facts that produced this alert, frozen. Explainable months later,
    # replayable against any rule version.
    fact_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    triggered_by_call_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("call_attempts.id"))
    sla_due_at: Mapped[datetime.datetime] = _ts(nullable=False)
    closed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))  # ES-07: named user
    closed_at: Mapped[datetime.datetime | None] = _ts()
    created_at: Mapped[datetime.datetime] = _created_at()


class AlertEvent(Base):
    __tablename__ = "alert_events"

    id: Mapped[uuid.UUID] = _uuid_pk()
    alert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("alerts.id"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)  # notified | delivered | acknowledged | ...
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    actor_caregiver_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("caregivers.id"))
    note: Mapped[str | None] = mapped_column(Text)  # DB-04: the action taken, retained in the record
    occurred_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = _uuid_pk()
    alert_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("alerts.id"))
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id"), nullable=False)
    recipient_caregiver_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("caregivers.id"))
    recipient_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    channel: Mapped[str] = mapped_column(Text, nullable=False)  # sms | whatsapp | voice | dashboard
    # ES-04 / GV-02: what was actually sent, after filtering to consented categories.
    body: Mapped[str] = mapped_column(Text, nullable=False)
    sent_at: Mapped[datetime.datetime | None] = _ts()
    delivered_at: Mapped[datetime.datetime | None] = _ts()
    acknowledged_at: Mapped[datetime.datetime | None] = _ts()
    created_at: Mapped[datetime.datetime] = _created_at()


# --------------------------------------------------------------------------- #
# Progress — PR-01
# --------------------------------------------------------------------------- #


class CareProgressDaily(Base):
    __tablename__ = "care_progress_daily"
    __table_args__ = (Index("care_progress_daily_idx", "patient_id", "on_date", unique=True),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id"), nullable=False)
    on_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    score: Mapped[Decimal] = mapped_column(Numeric, nullable=False)
    components: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)  # per-component scores
    # The weights IN FORCE when this was computed, so a historical score can always
    # be explained even after the weights change.
    weights_used: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    computed_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


# --------------------------------------------------------------------------- #
# Audit — GV-03..05
# Append-only, RANGE-partitioned by month. The application role gets INSERT and
# SELECT only (enforced by grants in the migration); a BEFORE UPDATE OR DELETE
# trigger is the second lock. No foreign keys: an audit row outlives everything.
# --------------------------------------------------------------------------- #


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (
        Index("audit_log_patient_idx", "patient_id", text("occurred_at DESC")),
        {"postgresql_partition_by": "RANGE (occurred_at)"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    occurred_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True, nullable=False, server_default=func.now()
    )
    actor_kind: Mapped[str] = mapped_column(Text, nullable=False)  # user | system | patient | caregiver
    actor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    patient_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    subject_table: Mapped[str | None] = mapped_column(Text)
    subject_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    before_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # GV-04
    after_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    content_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    rule_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
