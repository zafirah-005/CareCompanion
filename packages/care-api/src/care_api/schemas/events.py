"""Read-only schemas for event and derived rows.

These are produced by the voice runner, scheduler, rules engine and reporting —
never POSTed through the care-api onboarding surface — so they have no ``*Create``.
"""

from __future__ import annotations

import datetime
import enum
import uuid
from decimal import Decimal

from pydantic import JsonValue

from care_api.db.enums import (
    AlertSeverity,
    AlertState,
    CallDirection,
    CallDisposition,
    CaptureState,
    DoseState,
    LanguageCode,
    RuleScopeKind,
    SymptomTrend,
)
from care_api.schemas.common import InputModel, ORMModel


class AlertActionKind(enum.StrEnum):
    """Application-level vocabulary for what a care-team member did about an
    alert — not backed by a DB enum/column (``alert_events`` only has a free
    ``kind``/``note`` text pair; see ``db/schema.sql``), so this lives at the
    schema layer rather than in ``db/enums.py`` alongside the Postgres-backed
    enums. ``services.alerts`` imports it from here, matching the existing
    services-depend-on-schemas import direction (not the reverse)."""

    CALLED_CAREGIVER = "called_caregiver"
    ESCALATED_TO_DOCTOR = "escalated_to_doctor"
    NO_ACTION_NEEDED = "no_action_needed"
    OTHER = "other"


class DoseEventRead(ORMModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    schedule_id: uuid.UUID
    scheduled_for: datetime.datetime
    state: DoseState
    confirmed_at: datetime.datetime | None
    deferral_count: int
    reason: str | None
    call_id: uuid.UUID | None
    created_at: datetime.datetime


class ActivityEventRead(ORMModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    activity_id: uuid.UUID
    occurred_on: datetime.date
    completed: bool | None
    capture: CaptureState
    detail: dict[str, object]
    call_id: uuid.UUID | None
    created_at: datetime.datetime


class VitalReadingRead(ORMModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    vital: str
    capture: CaptureState  # VT-05: three-state; never read `value` without checking this
    value: Decimal | None
    confirmed_by_readback: bool
    reported_at: datetime.datetime
    call_id: uuid.UUID | None
    created_at: datetime.datetime


class SymptomReportRead(ORMModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    symptom: str
    is_configured: bool
    capture: CaptureState
    severity: int | None
    trend: SymptomTrend
    verbatim: str | None
    reported_on: datetime.date
    call_id: uuid.UUID | None
    created_at: datetime.datetime


class CallAttemptRead(ORMModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    programme_id: uuid.UUID
    direction: CallDirection
    purpose: str
    attempt_number: int
    carrier_call_id: str | None
    disposition: CallDisposition | None
    answered_by_patient: bool | None
    language_used: LanguageCode | None
    started_at: datetime.datetime | None
    ended_at: datetime.datetime | None
    recording_uri: str | None
    transcript_uri: str | None
    resumed_from_node: str | None
    created_at: datetime.datetime


class CallTurnRead(ORMModel):
    id: uuid.UUID
    call_id: uuid.UUID
    sequence: int
    node_id: str
    slot: str | None
    prompt_content_id: uuid.UUID | None
    prompt_content_version: int | None
    raw_asr: str | None
    # Any JSON value, not just an object: the dialogue engine saves a yes/no slot as
    # ``true``/``false`` and a number slot as a number (dialogue_engine.validators.SlotValue).
    normalised_value: JsonValue | None
    asr_confidence: Decimal | None
    reask_count: int
    capture: CaptureState
    occurred_at: datetime.datetime


class ContentItemRead(ORMModel):
    id: uuid.UUID
    key: str
    kind: str
    created_at: datetime.datetime


class ContentVersionRead(ORMModel):
    id: uuid.UUID
    content_id: uuid.UUID
    version: int
    language: LanguageCode
    body: str
    variables: list[str]
    audio_uri: str | None
    approved_by: str
    approved_at: datetime.datetime
    created_at: datetime.datetime


class ContentGapRead(ORMModel):
    id: uuid.UUID
    patient_id: uuid.UUID | None
    call_id: uuid.UUID | None
    question_verbatim: str
    language: LanguageCode
    routed_to: str | None
    created_at: datetime.datetime


class RuleRead(ORMModel):
    id: uuid.UUID
    key: str
    created_at: datetime.datetime


class RuleVersionRead(ORMModel):
    id: uuid.UUID
    rule_id: uuid.UUID
    version: int
    scope_kind: RuleScopeKind
    scope_ref: uuid.UUID | None
    condition: dict[str, object]
    severity: AlertSeverity
    sla_minutes: int
    pathway: list[str]
    hot: bool
    emergency_content_key: str | None
    authored_by_user_id: uuid.UUID | None
    effective_from: datetime.datetime
    created_at: datetime.datetime


class AlertRead(ORMModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    rule_version_id: uuid.UUID
    severity: AlertSeverity
    state: AlertState
    fact_snapshot: dict[str, object]  # ES-05: frozen facts that produced the alert
    triggered_by_call_id: uuid.UUID | None
    sla_due_at: datetime.datetime
    closed_by_user_id: uuid.UUID | None
    closed_at: datetime.datetime | None
    created_at: datetime.datetime


class AlertEventRead(ORMModel):
    id: uuid.UUID
    alert_id: uuid.UUID
    kind: str
    actor_user_id: uuid.UUID | None
    actor_caregiver_id: uuid.UUID | None
    note: str | None
    occurred_at: datetime.datetime


class AlertActionCreate(InputModel):
    """POST /alerts/{id}/actions body. ``note`` is required when
    ``action == OTHER`` — enforced again in ``record_alert_action`` itself
    (not just here), since the service is a valid call site on its own."""

    action: AlertActionKind
    note: str | None = None


class AlertCloseCreate(InputModel):
    """POST /alerts/{id}/close body. ``closed_by_user_id`` is never taken
    from the request — it's always the resolved actor (ES-07) — so this only
    carries the optional free-text note ``close_alert`` already accepts."""

    note: str | None = None


class NotificationRead(ORMModel):
    id: uuid.UUID
    alert_id: uuid.UUID | None
    patient_id: uuid.UUID
    recipient_caregiver_id: uuid.UUID | None
    recipient_user_id: uuid.UUID | None
    channel: str
    body: str
    sent_at: datetime.datetime | None
    delivered_at: datetime.datetime | None
    acknowledged_at: datetime.datetime | None
    created_at: datetime.datetime


class CareProgressDailyRead(ORMModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    on_date: datetime.date
    score: Decimal
    components: dict[str, object]
    weights_used: dict[str, object]
    computed_at: datetime.datetime


class AuditLogRead(ORMModel):
    id: int
    occurred_at: datetime.datetime
    actor_kind: str
    actor_id: uuid.UUID | None
    patient_id: uuid.UUID | None
    event_type: str
    subject_table: str | None
    subject_id: uuid.UUID | None
    before_value: dict[str, object] | None
    after_value: dict[str, object] | None
    content_version_id: uuid.UUID | None
    rule_version_id: uuid.UUID | None
