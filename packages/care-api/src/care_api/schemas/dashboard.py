"""Phase 4 §3: read schemas for the care-team dashboard — patient list,
priority ranking, and the consolidated patient view.

These compose existing ``*Read`` schemas (``schemas/events.py``,
``schemas/care_plan.py``) rather than duplicating their fields, per the
dashboard-endpoints plan. Nothing here is POSTed by a client, so there are no
``*Create`` counterparts.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

from care_api.db.enums import AlertSeverity, CallDisposition, LanguageCode
from care_api.schemas.care_plan import (
    AppointmentRead,
    CareActivityRead,
    MedicationRead,
    MedicationScheduleRead,
    VitalsConfigRead,
)
from care_api.schemas.common import ORMModel
from care_api.schemas.events import (
    AlertEventRead,
    AlertRead,
    CallTurnRead,
    SymptomReportRead,
    VitalReadingRead,
)

#: Re-exported under the dashboard-domain name the phase-4 plan uses. Kept as
#: a plain alias (not a redeclared class) so the appointment shape has exactly
#: one field list to maintain.
UpcomingAppointmentRead = AppointmentRead


# --------------------------------------------------------------------------- #
# GET /dashboard/patients
# --------------------------------------------------------------------------- #


class PatientSummaryRead(ORMModel):
    patient_id: uuid.UUID
    full_name: str
    #: None iff the patient has no active programme to compute adherence
    #: against yet — never a misleading 0%. Mirrors AdherenceResult's own
    #: None-iff-nothing-to-compute convention.
    adherence_ratio: Decimal | None
    missed_count_7d: int
    open_alert_count: int
    highest_open_alert_severity: AlertSeverity | None
    #: A short human string, e.g. "breathlessness: worsened" — sourced
    #: entirely from the patient's FactSnapshot, never a separate query.
    symptom_trend_summary: str | None
    next_appointment_at: datetime.datetime | None


# --------------------------------------------------------------------------- #
# GET /dashboard/priority
# --------------------------------------------------------------------------- #


class PriorityPatientRead(ORMModel):
    patient_id: uuid.UUID
    full_name: str
    rank: int
    #: Formatted strings (services.dashboard._reason), most urgent alert
    #: first — the frontend renders these verbatim, never re-deriving them.
    reasons: list[str]
    highest_severity: AlertSeverity
    open_alert_count: int
    oldest_open_alert_age_minutes: int


# --------------------------------------------------------------------------- #
# GET /dashboard/patients/{patient_id}
# --------------------------------------------------------------------------- #


class MedicationWithSchedulesRead(ORMModel):
    medication: MedicationRead
    schedules: list[MedicationScheduleRead]


class CarePlanRead(ORMModel):
    medications: list[MedicationWithSchedulesRead]
    care_activities: list[CareActivityRead]
    vitals_config: list[VitalsConfigRead]


class CallHistoryEntryRead(ORMModel):
    """One ``call_attempts`` row plus its ``call_turns`` — the transcript
    data (CallAttempt.transcript_uri is a separate, currently-unpopulated
    external blob reference; this IS the MVP transcript)."""

    id: uuid.UUID
    purpose: str
    disposition: CallDisposition | None
    started_at: datetime.datetime | None
    ended_at: datetime.datetime | None
    language_used: LanguageCode | None
    turns: list[CallTurnRead]


class AdherenceRead(ORMModel):
    """Mirrors ``services.adherence.AdherenceResult`` field-for-field —
    ``from_attributes`` validates straight from that dataclass."""

    scheduled: int
    taken: int
    missed: int
    pending: int
    deferred: int
    adherence_ratio: Decimal | None


class AlertWithReasonRead(AlertRead):
    """``AlertRead`` plus the rule's human key and this alert's own event
    history — extends rather than duplicates ``AlertRead``'s field list."""

    rule_key: str
    #: Plain-words explanation of which rule fired and why (services.alert_reason).
    reason: str
    events: list[AlertEventRead]


class PatientDetailRead(ORMModel):
    patient_id: uuid.UUID
    full_name: str
    preferred_language: LanguageCode
    diagnosis: str | None
    discharged_on: datetime.date | None
    care_plan: CarePlanRead
    call_history: list[CallHistoryEntryRead]
    symptom_timeline: list[SymptomReportRead]
    vitals: list[VitalReadingRead]
    adherence: AdherenceRead
    alerts: list[AlertWithReasonRead]
    upcoming_appointments: list[UpcomingAppointmentRead]


# --------------------------------------------------------------------------- #
# PR-01: GET /dashboard/patients/{patient_id}/progress, GET /dashboard/decline-review
# --------------------------------------------------------------------------- #


class CareProgressDailyRead(ORMModel):
    """Mirrors ``care_progress_daily`` field-for-field — the 7-day trend view
    and 30-day recovery journey are just a window of these."""

    on_date: datetime.date
    score: Decimal
    components: dict[str, object]
    weights_used: dict[str, object]
    computed_at: datetime.datetime


class ProgressTrendRead(ORMModel):
    #: Oldest first — however many days were requested (or exist).
    daily: list[CareProgressDailyRead]
    latest_score: Decimal | None
    trend_7d: Decimal | None
    trend_30d: Decimal | None


class DecliningPatientRead(ORMModel):
    """One row of the decline-review list — a SORT by ``trend_7d``, never a
    new alert evaluation (CLAUDE.md: threshold/severity logic belongs to
    rules-engine as data). A clinician who wants this to actually alert
    authors a rule against ``progress.trend_7d``."""

    patient_id: uuid.UUID
    full_name: str
    latest_score: Decimal | None
    trend_7d: Decimal | None
    trend_30d: Decimal | None
