"""MD-15: dose-level adherence for a day, programme-to-date, and any period —
and the central proof this survives a mid-programme prescription change.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from care_api.db.enums import DoseState
from care_api.db.models import DoseEvent, Medication, MedicationSchedule
from care_api.schemas.care_plan import MedicationScheduleCreate
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.services.adherence import (
    adherence_for_day,
    adherence_programme_to_date,
    calculate_adherence,
)
from care_api.services.care_plan import add_medication_schedule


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


@pytest.fixture
def medication(db_session: Session, registered_patient: PatientOnboardingResult) -> Medication:
    med = Medication(programme_id=registered_patient.programme.id, name="Metformin")
    db_session.add(med)
    db_session.flush()
    return med


def test_scheduled_equals_zero_reports_no_ratio(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    result = calculate_adherence(
        db_session,
        registered_patient.patient.id,
        start=datetime.datetime(2026, 9, 1, tzinfo=datetime.UTC),
        end=datetime.datetime(2026, 9, 2, tzinfo=datetime.UTC),
    )

    assert result.scheduled == 0
    assert result.adherence_ratio is None


def test_basic_ratio_over_a_period(
    db_session: Session, registered_patient: PatientOnboardingResult, medication: Medication
) -> None:
    schedule = MedicationSchedule(
        medication_id=medication.id,
        quantity="1 tablet",
        times_of_day=[datetime.time(8, 0)],
        effective_from=datetime.date(2026, 9, 1),
    )
    db_session.add(schedule)
    db_session.flush()
    patient_id = registered_patient.patient.id
    _dose_event(
        db_session,
        patient_id=patient_id,
        schedule_id=schedule.id,
        scheduled_for=datetime.datetime(2026, 9, 1, 8, 0, tzinfo=datetime.UTC),
        state=DoseState.TAKEN,
    )
    _dose_event(
        db_session,
        patient_id=patient_id,
        schedule_id=schedule.id,
        scheduled_for=datetime.datetime(2026, 9, 2, 8, 0, tzinfo=datetime.UTC),
        state=DoseState.MISSED,
    )
    _dose_event(
        db_session,
        patient_id=patient_id,
        schedule_id=schedule.id,
        scheduled_for=datetime.datetime(2026, 9, 3, 8, 0, tzinfo=datetime.UTC),
        state=DoseState.TAKEN,
    )

    result = calculate_adherence(
        db_session,
        patient_id,
        start=datetime.datetime(2026, 9, 1, tzinfo=datetime.UTC),
        end=datetime.datetime(2026, 9, 4, tzinfo=datetime.UTC),
    )

    assert result.scheduled == 3
    assert result.taken == 2
    assert result.missed == 1
    assert result.adherence_ratio == Decimal(2) / Decimal(3)


def test_adherence_for_day_derives_a_kolkata_calendar_day_window(
    db_session: Session, registered_patient: PatientOnboardingResult, medication: Medication
) -> None:
    schedule = MedicationSchedule(
        medication_id=medication.id,
        quantity="1 tablet",
        times_of_day=[datetime.time(8, 0)],
        effective_from=datetime.date(2026, 9, 1),
    )
    db_session.add(schedule)
    db_session.flush()
    patient_id = registered_patient.patient.id
    # 2026-09-01 20:00 UTC is 2026-09-02 01:30 IST — inside the *next* Kolkata day.
    _dose_event(
        db_session,
        patient_id=patient_id,
        schedule_id=schedule.id,
        scheduled_for=datetime.datetime(2026, 9, 1, 20, 0, tzinfo=datetime.UTC),
        state=DoseState.TAKEN,
    )

    on_the_1st = adherence_for_day(db_session, patient_id, datetime.date(2026, 9, 1))
    on_the_2nd = adherence_for_day(db_session, patient_id, datetime.date(2026, 9, 2))

    assert on_the_1st.scheduled == 0
    assert on_the_2nd.scheduled == 1


def test_adherence_programme_to_date_spans_from_the_start_date(
    db_session: Session, registered_patient: PatientOnboardingResult, medication: Medication
) -> None:
    schedule = MedicationSchedule(
        medication_id=medication.id,
        quantity="1 tablet",
        times_of_day=[datetime.time(8, 0)],
        effective_from=datetime.date(2026, 9, 1),
    )
    db_session.add(schedule)
    db_session.flush()
    patient_id = registered_patient.patient.id
    _dose_event(
        db_session,
        patient_id=patient_id,
        schedule_id=schedule.id,
        scheduled_for=datetime.datetime(2026, 9, 2, 8, 0, tzinfo=datetime.UTC),
        state=DoseState.TAKEN,
    )

    result = adherence_programme_to_date(
        db_session,
        patient_id,
        datetime.date(2026, 9, 1),
        datetime.datetime(2026, 9, 10, tzinfo=datetime.UTC),
    )

    assert result.scheduled == 1
    assert result.taken == 1


def test_adherence_survives_a_mid_programme_prescription_change_md15(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    medication: Medication,
    actor_user_id: uuid.UUID,
) -> None:
    """The task's explicit ask: adherence over a window spanning a schedule
    change must aggregate doses from BOTH schedules, not just the current one.
    """
    schedule_a = add_medication_schedule(
        db_session,
        medication.id,
        MedicationScheduleCreate(
            medication_id=medication.id,
            quantity="500 mg",
            times_of_day=[datetime.time(8, 0)],
            effective_from=datetime.date(2026, 9, 1),
        ),
        actor_user_id=actor_user_id,
    )
    patient_id = registered_patient.patient.id
    _dose_event(
        db_session,
        patient_id=patient_id,
        schedule_id=schedule_a.id,
        scheduled_for=datetime.datetime(2026, 9, 1, 8, 0, tzinfo=datetime.UTC),
        state=DoseState.TAKEN,
    )
    _dose_event(
        db_session,
        patient_id=patient_id,
        schedule_id=schedule_a.id,
        scheduled_for=datetime.datetime(2026, 9, 5, 8, 0, tzinfo=datetime.UTC),
        state=DoseState.MISSED,
    )

    # Mid-programme prescription change (exercises add_medication_schedule's
    # auto-supersede logic — MD-09): a new schedule for the same medication.
    schedule_b = add_medication_schedule(
        db_session,
        medication.id,
        MedicationScheduleCreate(
            medication_id=medication.id,
            quantity="1000 mg",
            times_of_day=[datetime.time(8, 0)],
            effective_from=datetime.date(2026, 9, 10),
        ),
        actor_user_id=actor_user_id,
    )
    assert schedule_b.id != schedule_a.id
    _dose_event(
        db_session,
        patient_id=patient_id,
        schedule_id=schedule_b.id,
        scheduled_for=datetime.datetime(2026, 9, 10, 8, 0, tzinfo=datetime.UTC),
        state=DoseState.TAKEN,
    )
    _dose_event(
        db_session,
        patient_id=patient_id,
        schedule_id=schedule_b.id,
        scheduled_for=datetime.datetime(2026, 9, 15, 8, 0, tzinfo=datetime.UTC),
        state=DoseState.TAKEN,
    )

    result = calculate_adherence(
        db_session,
        patient_id,
        start=datetime.datetime(2026, 9, 1, tzinfo=datetime.UTC),
        end=datetime.datetime(2026, 9, 20, tzinfo=datetime.UTC),
    )

    # 4 doses total across both schedules: 3 taken, 1 missed.
    assert result.scheduled == 4
    assert result.taken == 3
    assert result.missed == 1
    assert result.adherence_ratio == Decimal(3) / Decimal(4)
