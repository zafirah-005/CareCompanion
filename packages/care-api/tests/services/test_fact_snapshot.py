"""3.4: projecting current DB state into a ``rules_engine.FactSnapshot`` — the
one genuinely new piece of backend logic the rule builder's preview needs.

``registered_patient`` and ``facility_id`` come from ``conftest.py``.
"""

from __future__ import annotations

import datetime
import uuid

from sqlalchemy.orm import Session

from care_api.db.enums import (
    CallDirection,
    CallDisposition,
    CaptureState,
    DoseState,
    ProgrammeStatus,
    SymptomTrend,
)
from care_api.db.models import CallAttempt, CareProgramme, DoseEvent, SymptomReport, VitalReading
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.services.fact_snapshot import active_patient_ids, build_fact_snapshot

_NOW = datetime.datetime(2026, 9, 15, tzinfo=datetime.UTC)


def _symptom_report(
    db_session: Session,
    *,
    patient_id: uuid.UUID,
    symptom: str,
    severity: int,
    trend: SymptomTrend,
    reported_on: datetime.date,
) -> SymptomReport:
    report = SymptomReport(
        patient_id=patient_id,
        symptom=symptom,
        is_configured=True,
        capture=CaptureState.VALUE,
        severity=severity,
        trend=trend,
        reported_on=reported_on,
    )
    db_session.add(report)
    db_session.flush()
    return report


def _vital_reading(
    db_session: Session,
    *,
    patient_id: uuid.UUID,
    vital: str,
    value: float,
    reported_at: datetime.datetime,
) -> VitalReading:
    reading = VitalReading(
        patient_id=patient_id,
        vital=vital,
        capture=CaptureState.VALUE,
        value=value,
        reported_at=reported_at,
    )
    db_session.add(reading)
    db_session.flush()
    return reading


def _dose_event(
    db_session: Session,
    *,
    patient_id: uuid.UUID,
    schedule_id: uuid.UUID,
    scheduled_for: datetime.datetime,
    state: DoseState,
) -> DoseEvent:
    event = DoseEvent(
        patient_id=patient_id, schedule_id=schedule_id, scheduled_for=scheduled_for, state=state
    )
    db_session.add(event)
    db_session.flush()
    return event


def _call_attempt(
    db_session: Session,
    *,
    patient_id: uuid.UUID,
    programme_id: uuid.UUID,
    disposition: CallDisposition,
    created_at: datetime.datetime,
) -> CallAttempt:
    attempt = CallAttempt(
        patient_id=patient_id,
        programme_id=programme_id,
        direction=CallDirection.OUTBOUND,
        purpose="morning_checkin",
        disposition=disposition,
        created_at=created_at,
    )
    db_session.add(attempt)
    db_session.flush()
    return attempt


def test_symptoms_report_latest_value_and_consecutive_worsening_streak(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    patient_id = registered_patient.patient.id
    _symptom_report(
        db_session,
        patient_id=patient_id,
        symptom="breathlessness",
        severity=4,
        trend=SymptomTrend.UNCHANGED,
        reported_on=datetime.date(2026, 9, 10),
    )
    _symptom_report(
        db_session,
        patient_id=patient_id,
        symptom="breathlessness",
        severity=6,
        trend=SymptomTrend.WORSENED,
        reported_on=datetime.date(2026, 9, 12),
    )
    _symptom_report(
        db_session,
        patient_id=patient_id,
        symptom="breathlessness",
        severity=8,
        trend=SymptomTrend.WORSENED,
        reported_on=datetime.date(2026, 9, 14),
    )

    facts = build_fact_snapshot(db_session, patient_id, now=_NOW)

    symptom = facts.symptoms["breathlessness"]
    assert symptom.severity == 8
    assert symptom.worsening_day_count == 2


def test_vitals_report_latest_value_and_seven_day_window(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    patient_id = registered_patient.patient.id
    _vital_reading(
        db_session,
        patient_id=patient_id,
        vital="spo2",
        value=95,
        reported_at=_NOW - datetime.timedelta(days=10),
    )
    _vital_reading(
        db_session,
        patient_id=patient_id,
        vital="spo2",
        value=90,
        reported_at=_NOW - datetime.timedelta(days=3),
    )
    _vital_reading(
        db_session,
        patient_id=patient_id,
        vital="spo2",
        value=92,
        reported_at=_NOW - datetime.timedelta(days=1),
    )

    facts = build_fact_snapshot(db_session, patient_id, now=_NOW)

    vital = facts.vitals["spo2"]
    assert vital.latest_value == 92
    assert vital.window.count == 2
    assert vital.window.min == 90
    assert vital.window.max == 92


def test_adherence_reports_taken_streak_and_missed_counts(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    from care_api.db.models import Medication, MedicationSchedule

    patient_id = registered_patient.patient.id
    medication = Medication(programme_id=registered_patient.programme.id, name="Metformin")
    db_session.add(medication)
    db_session.flush()
    schedule = MedicationSchedule(
        medication_id=medication.id,
        quantity="1 tablet",
        times_of_day=[datetime.time(8, 0)],
        effective_from=datetime.date(2026, 9, 1),
    )
    db_session.add(schedule)
    db_session.flush()

    _dose_event(
        db_session,
        patient_id=patient_id,
        schedule_id=schedule.id,
        scheduled_for=_NOW - datetime.timedelta(days=5),
        state=DoseState.MISSED,
    )
    _dose_event(
        db_session,
        patient_id=patient_id,
        schedule_id=schedule.id,
        scheduled_for=_NOW - datetime.timedelta(days=2),
        state=DoseState.TAKEN,
    )
    _dose_event(
        db_session,
        patient_id=patient_id,
        schedule_id=schedule.id,
        scheduled_for=_NOW - datetime.timedelta(days=1),
        state=DoseState.TAKEN,
    )

    facts = build_fact_snapshot(db_session, patient_id, now=_NOW)

    assert facts.adherence.taken_streak_days == 2
    assert facts.adherence.missed_count_7d == 1


def test_contact_reports_consecutive_failures_from_most_recent_calls(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    patient_id = registered_patient.patient.id
    programme_id = registered_patient.programme.id
    _call_attempt(
        db_session,
        patient_id=patient_id,
        programme_id=programme_id,
        disposition=CallDisposition.COMPLETED,
        created_at=_NOW - datetime.timedelta(days=3),
    )
    _call_attempt(
        db_session,
        patient_id=patient_id,
        programme_id=programme_id,
        disposition=CallDisposition.NO_ANSWER,
        created_at=_NOW - datetime.timedelta(days=2),
    )
    _call_attempt(
        db_session,
        patient_id=patient_id,
        programme_id=programme_id,
        disposition=CallDisposition.NO_ANSWER,
        created_at=_NOW - datetime.timedelta(days=1),
    )

    facts = build_fact_snapshot(db_session, patient_id, now=_NOW)

    assert facts.contact.consecutive_failures == 2


def test_progress_is_unavailable_before_any_row_is_materialised(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    facts = build_fact_snapshot(db_session, registered_patient.patient.id, now=_NOW)

    assert facts.progress.latest_score is None
    assert facts.progress.trend_7d is None
    assert facts.progress.trend_30d is None


def test_progress_reads_materialised_rows_and_computes_trend(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    from care_api.db.models import CareProgressDaily

    patient_id = registered_patient.patient.id
    for offset, score in ((2, 60), (1, 65), (0, 90)):
        db_session.add(
            CareProgressDaily(
                patient_id=patient_id,
                on_date=_NOW.date() - datetime.timedelta(days=offset),
                score=score,
                components={},
                weights_used={},
                computed_at=_NOW,
            )
        )
    db_session.flush()

    facts = build_fact_snapshot(db_session, patient_id, now=_NOW)

    assert facts.progress.latest_score == 90.0
    assert facts.progress.trend_7d == 27.5


def test_active_patient_ids_only_includes_active_programmes(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    assert active_patient_ids(db_session) == []

    programme = db_session.get(CareProgramme, registered_patient.programme.id)
    assert programme is not None
    programme.status = ProgrammeStatus.ACTIVE
    db_session.flush()

    assert active_patient_ids(db_session) == [registered_patient.patient.id]
