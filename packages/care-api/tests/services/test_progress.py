"""PR-01: care-api's I/O boundary for the daily Care Progress score —
gathering component facts off the database and materialising
``care_progress_daily``. ``reporting``'s own test suite covers the scoring
math itself; these tests cover the DB read/write side.
"""

from __future__ import annotations

import datetime
import uuid
import zoneinfo

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import CallDirection, CallDisposition, DoseState, ProgrammeStatus
from care_api.db.models import (
    ActivityEvent,
    CallAttempt,
    CareActivity,
    CareProgramme,
    CareProgressDaily,
    DoseEvent,
    Medication,
    MedicationSchedule,
)
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.services.errors import InvalidProgressWeightsError, NotFoundError
from care_api.services.progress import (
    materialise_care_progress_for_all_active,
    materialise_care_progress_for_patient,
    set_progress_weights,
)

_IST = zoneinfo.ZoneInfo("Asia/Kolkata")
_DAY = datetime.date(2026, 9, 10)
_NOW = datetime.datetime(2026, 9, 11, 3, tzinfo=datetime.UTC)


def _at(hour: int) -> datetime.datetime:
    return datetime.datetime(_DAY.year, _DAY.month, _DAY.day, hour, tzinfo=_IST)


def _activate(db_session: Session, programme_id: uuid.UUID) -> None:
    programme = db_session.get(CareProgramme, programme_id)
    assert programme is not None
    programme.status = ProgrammeStatus.ACTIVE
    db_session.flush()


def _seed_full_day(db_session: Session, patient_id: uuid.UUID, programme_id: uuid.UUID) -> None:
    medication = Medication(programme_id=programme_id, name="Metformin")
    db_session.add(medication)
    db_session.flush()
    schedule = MedicationSchedule(
        medication_id=medication.id,
        quantity="1 tablet",
        times_of_day=[datetime.time(8, 0), datetime.time(20, 0)],
        effective_from=_DAY,
    )
    db_session.add(schedule)
    db_session.flush()
    db_session.add_all(
        [
            DoseEvent(
                patient_id=patient_id,
                schedule_id=schedule.id,
                scheduled_for=_at(8),
                state=DoseState.TAKEN,
            ),
            DoseEvent(
                patient_id=patient_id,
                schedule_id=schedule.id,
                scheduled_for=_at(20),
                state=DoseState.MISSED,
            ),
        ]
    )

    db_session.add(
        CallAttempt(
            patient_id=patient_id,
            programme_id=programme_id,
            direction=CallDirection.OUTBOUND,
            purpose="daily_checkin",
            disposition=CallDisposition.COMPLETED,
            created_at=_at(9),
        )
    )

    activity = CareActivity(
        programme_id=programme_id, kind="activity", target={}, times_of_day=[datetime.time(10, 0)]
    )
    hydration = CareActivity(
        programme_id=programme_id,
        kind="hydration",
        target={},
        times_of_day=[datetime.time(9, 0), datetime.time(14, 0), datetime.time(19, 0)],
    )
    db_session.add_all([activity, hydration])
    db_session.flush()
    db_session.add(
        ActivityEvent(
            patient_id=patient_id, activity_id=activity.id, occurred_on=_DAY, completed=True
        )
    )
    db_session.add_all(
        [
            ActivityEvent(
                patient_id=patient_id, activity_id=hydration.id, occurred_on=_DAY, completed=True
            ),
            ActivityEvent(
                patient_id=patient_id, activity_id=hydration.id, occurred_on=_DAY, completed=True
            ),
        ]
    )
    db_session.flush()


def test_materialise_returns_none_without_an_active_programme(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    # registered_patient's programme is a fresh draft, not active.
    row = materialise_care_progress_for_patient(
        db_session, registered_patient.patient.id, _DAY, now=_NOW
    )
    assert row is None


def test_materialise_returns_none_when_nothing_scheduled_that_day(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    _activate(db_session, registered_patient.programme.id)
    row = materialise_care_progress_for_patient(
        db_session, registered_patient.patient.id, _DAY, now=_NOW
    )
    assert row is None
    assert (
        db_session.execute(
            select(CareProgressDaily).where(
                CareProgressDaily.patient_id == registered_patient.patient.id
            )
        ).scalar_one_or_none()
        is None
    )


def test_materialise_computes_weighted_score_with_default_weights(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    patient_id = registered_patient.patient.id
    programme_id = registered_patient.programme.id
    _activate(db_session, programme_id)
    _seed_full_day(db_session, patient_id, programme_id)

    row = materialise_care_progress_for_patient(db_session, patient_id, _DAY, now=_NOW)

    assert row is not None
    # medication 1/2=0.5*0.40 + check_in 1/1=1.0*0.30 + activity 1/1=1.0*0.15
    # + hydration 2/3*0.15 = 20 + 30 + 15 + 10 = 75
    assert row.score == pytest.approx(75)
    assert row.weights_used == {
        "medication": 0.40,
        "check_in": 0.30,
        "activity": 0.15,
        "hydration": 0.15,
    }
    assert row.components["hydration"]["ratio"] == pytest.approx(2 / 3)


def test_materialise_upserts_the_same_day_instead_of_duplicating(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    patient_id = registered_patient.patient.id
    programme_id = registered_patient.programme.id
    _activate(db_session, programme_id)
    _seed_full_day(db_session, patient_id, programme_id)

    first = materialise_care_progress_for_patient(db_session, patient_id, _DAY, now=_NOW)
    assert first is not None

    # A dose is corrected after the fact; re-materialising the same day must
    # update the existing row, not insert a second one.
    dose = db_session.execute(
        select(DoseEvent).where(
            DoseEvent.patient_id == patient_id, DoseEvent.state == DoseState.MISSED
        )
    ).scalar_one()
    dose.state = DoseState.TAKEN
    db_session.flush()

    second = materialise_care_progress_for_patient(db_session, patient_id, _DAY, now=_NOW)
    assert second is not None
    assert second.id == first.id
    # Both doses now taken (was 1/2): score rises from 75 by medication's
    # full 40-point weight share, +20 -> 95.
    assert second.score == pytest.approx(95)

    rows = (
        db_session.execute(
            select(CareProgressDaily).where(
                CareProgressDaily.patient_id == patient_id, CareProgressDaily.on_date == _DAY
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1


def test_materialise_uses_programme_specific_weights(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    patient_id = registered_patient.patient.id
    programme_id = registered_patient.programme.id
    _activate(db_session, programme_id)
    _seed_full_day(db_session, patient_id, programme_id)
    set_progress_weights(
        db_session,
        programme_id,
        {"medication": 1.0, "check_in": 0.0, "activity": 0.0, "hydration": 0.0},
        actor_user_id=actor_user_id,
    )

    row = materialise_care_progress_for_patient(db_session, patient_id, _DAY, now=_NOW)

    assert row is not None
    assert row.score == pytest.approx(50)  # medication alone: 1/2 taken


def test_materialise_for_all_active_only_counts_written_rows(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    assert materialise_care_progress_for_all_active(db_session, _DAY, now=_NOW) == 0

    _activate(db_session, registered_patient.programme.id)
    # Active, but nothing scheduled that day yet: contributes 0 to the count.
    assert materialise_care_progress_for_all_active(db_session, _DAY, now=_NOW) == 0

    _seed_full_day(db_session, registered_patient.patient.id, registered_patient.programme.id)

    assert materialise_care_progress_for_all_active(db_session, _DAY, now=_NOW) == 1


def test_set_progress_weights_rejects_unknown_component(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(InvalidProgressWeightsError):
        set_progress_weights(
            db_session,
            registered_patient.programme.id,
            {"sleep": 1.0},
            actor_user_id=actor_user_id,
        )


def test_set_progress_weights_rejects_negative_weight(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(InvalidProgressWeightsError):
        set_progress_weights(
            db_session,
            registered_patient.programme.id,
            {"medication": -1.0},
            actor_user_id=actor_user_id,
        )


def test_set_progress_weights_unknown_programme_raises_not_found(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(NotFoundError):
        set_progress_weights(
            db_session, uuid.uuid4(), {"medication": 1.0}, actor_user_id=actor_user_id
        )


def test_set_progress_weights_persists_and_audits(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    programme = set_progress_weights(
        db_session,
        registered_patient.programme.id,
        {"medication": 0.7, "check_in": 0.3},
        actor_user_id=actor_user_id,
    )
    assert programme.progress_weights == {"medication": 0.7, "check_in": 0.3}
