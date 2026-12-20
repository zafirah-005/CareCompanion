"""MD-12/13/14: recording a dose confirmation call's outcome — taken, missed,
or a "remind me later" deferral request. No scheduler exists yet (an empty
scaffold), so dose_events are seeded directly via the ORM here, exactly as
MD-10's docstring says the (future) scheduler would create them ahead of time.
"""

from __future__ import annotations

import datetime
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import DoseState
from care_api.db.models import AuditLog, DoseEvent, Medication, MedicationSchedule
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.services.dose import defer_dose, record_dose_missed, record_dose_taken
from care_api.services.errors import NotFoundError
from dialogue_engine.medication import CAP_REACHED_REASON, WINDOW_ELAPSED_REASON

_SCHEDULED_FOR = datetime.datetime(2026, 9, 6, 8, 0, tzinfo=datetime.UTC)


@pytest.fixture
def dose_event(db_session: Session, registered_patient: PatientOnboardingResult) -> DoseEvent:
    medication = Medication(programme_id=registered_patient.programme.id, name="Metformin")
    db_session.add(medication)
    db_session.flush()
    schedule = MedicationSchedule(
        medication_id=medication.id,
        quantity="500 mg",
        times_of_day=[datetime.time(8, 0)],
        deferral_window_minutes=60,
        max_deferrals=2,
        effective_from=datetime.date(2026, 9, 1),
    )
    db_session.add(schedule)
    db_session.flush()
    event = DoseEvent(
        patient_id=registered_patient.patient.id,
        schedule_id=schedule.id,
        scheduled_for=_SCHEDULED_FOR,
    )
    db_session.add(event)
    db_session.flush()
    return event


# --------------------------------------------------------------------------- #
# record_dose_taken (MD-12)
# --------------------------------------------------------------------------- #


def test_record_dose_taken_sets_state_and_confirmed_at(
    db_session: Session, dose_event: DoseEvent, actor_user_id: uuid.UUID
) -> None:
    confirmed_at = _SCHEDULED_FOR + datetime.timedelta(minutes=5)

    result = record_dose_taken(
        db_session,
        dose_event.id,
        confirmed_at=confirmed_at,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    assert result.state is DoseState.TAKEN
    assert result.confirmed_at == confirmed_at


def test_record_dose_taken_writes_an_audit_row(
    db_session: Session, dose_event: DoseEvent, actor_user_id: uuid.UUID
) -> None:
    record_dose_taken(
        db_session,
        dose_event.id,
        confirmed_at=_SCHEDULED_FOR,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    entry = db_session.execute(
        select(AuditLog).where(
            AuditLog.subject_table == "dose_events",
            AuditLog.subject_id == dose_event.id,
            AuditLog.event_type == "dose_event.taken",
        )
    ).scalar_one()
    assert entry.actor_kind == "patient"
    assert entry.before_value is not None
    assert entry.before_value["state"] == "pending"
    assert entry.after_value is not None
    assert entry.after_value["state"] == "taken"


def test_record_dose_taken_for_an_unknown_dose_event_is_not_found(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(NotFoundError):
        record_dose_taken(
            db_session,
            uuid.uuid4(),
            confirmed_at=_SCHEDULED_FOR,
            actor_kind="patient",
            actor_id=actor_user_id,
        )


# --------------------------------------------------------------------------- #
# record_dose_missed (MD-13)
# --------------------------------------------------------------------------- #


def test_record_dose_missed_sets_state_and_reason_with_no_confirmed_at(
    db_session: Session, dose_event: DoseEvent, actor_user_id: uuid.UUID
) -> None:
    result = record_dose_missed(
        db_session, dose_event.id, reason="I forgot", actor_kind="patient", actor_id=actor_user_id
    )

    assert result.state is DoseState.MISSED
    assert result.reason == "I forgot"
    assert result.confirmed_at is None


def test_record_dose_missed_for_an_unknown_dose_event_is_not_found(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(NotFoundError):
        record_dose_missed(
            db_session,
            uuid.uuid4(),
            reason="I forgot",
            actor_kind="patient",
            actor_id=actor_user_id,
        )


# --------------------------------------------------------------------------- #
# defer_dose (MD-14) — reuses dialogue_engine.medication.decide_deferral
# --------------------------------------------------------------------------- #


def test_defer_dose_granted_reschedules_and_increments_the_count(
    db_session: Session, dose_event: DoseEvent, actor_user_id: uuid.UUID
) -> None:
    requested_at = _SCHEDULED_FOR + datetime.timedelta(minutes=5)

    result = defer_dose(
        db_session,
        dose_event.id,
        requested_at=requested_at,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    assert result.state is DoseState.DEFERRED
    assert result.scheduled_for == requested_at + datetime.timedelta(minutes=30)
    assert result.deferral_count == 1

    entry = db_session.execute(
        select(AuditLog).where(
            AuditLog.subject_table == "dose_events",
            AuditLog.subject_id == dose_event.id,
            AuditLog.event_type == "dose_event.deferred",
        )
    ).scalar_one()
    assert entry.after_value is not None
    assert entry.after_value["state"] == "deferred"


def test_defer_dose_refused_at_the_cap_is_recorded_as_missed(
    db_session: Session, dose_event: DoseEvent, actor_user_id: uuid.UUID
) -> None:
    dose_event.deferral_count = 2  # matches the fixture's max_deferrals=2
    db_session.flush()

    result = defer_dose(
        db_session,
        dose_event.id,
        requested_at=_SCHEDULED_FOR + datetime.timedelta(minutes=5),
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    assert result.state is DoseState.MISSED
    assert result.reason == CAP_REACHED_REASON

    entry = db_session.execute(
        select(AuditLog).where(
            AuditLog.subject_table == "dose_events",
            AuditLog.subject_id == dose_event.id,
            AuditLog.event_type == "dose_event.deferral_declined",
        )
    ).scalar_one()
    assert entry.after_value is not None
    assert entry.after_value["reason"] == CAP_REACHED_REASON


def test_defer_dose_refused_past_the_window_is_recorded_as_missed(
    db_session: Session, dose_event: DoseEvent, actor_user_id: uuid.UUID
) -> None:
    result = defer_dose(
        db_session,
        dose_event.id,
        requested_at=_SCHEDULED_FOR + datetime.timedelta(minutes=60),  # window is 60 minutes
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    assert result.state is DoseState.MISSED
    assert result.reason == WINDOW_ELAPSED_REASON


def test_defer_dose_for_an_unknown_dose_event_is_not_found(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(NotFoundError):
        defer_dose(
            db_session,
            uuid.uuid4(),
            requested_at=_SCHEDULED_FOR,
            actor_kind="patient",
            actor_id=actor_user_id,
        )
