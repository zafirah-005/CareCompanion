"""LS-07: recording a voice-captured activity completion event. ``CareActivity``
is seeded directly via ``add_care_activity`` first, exactly as ``test_dose.py``
seeds Medication+MedicationSchedule before exercising ``dose.py``.
"""

from __future__ import annotations

import datetime
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import CaptureState
from care_api.db.models import AuditLog
from care_api.schemas.care_plan import CareActivityCreate, CareActivityRead
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.services.care_plan import add_care_activity
from care_api.services.lifestyle import record_activity_event

_OCCURRED_ON = datetime.date(2026, 9, 6)


@pytest.fixture
def meal_activity(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> CareActivityRead:
    return add_care_activity(
        db_session,
        CareActivityCreate(
            programme_id=registered_patient.programme.id,
            kind="meal",
            target={"description": "low-salt diet"},
        ),
        actor_user_id=actor_user_id,
    )


def test_record_activity_event_completed_with_no_detail(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    meal_activity: CareActivityRead,
    actor_user_id: uuid.UUID,
) -> None:
    result = record_activity_event(
        db_session,
        patient_id=registered_patient.patient.id,
        activity_id=meal_activity.id,
        occurred_on=_OCCURRED_ON,
        completed=True,
        capture=CaptureState.VALUE,
        detail={},
        call_id=None,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    assert result.completed is True
    assert result.capture is CaptureState.VALUE
    assert result.detail == {}


def test_record_activity_event_completed_with_pain_detail(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    meal_activity: CareActivityRead,
    actor_user_id: uuid.UUID,
) -> None:
    result = record_activity_event(
        db_session,
        patient_id=registered_patient.patient.id,
        activity_id=meal_activity.id,
        occurred_on=_OCCURRED_ON,
        completed=True,
        capture=CaptureState.VALUE,
        detail={"pain": 4},
        call_id=None,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    assert result.completed is True
    assert result.detail == {"pain": 4}


def test_record_activity_event_not_completed_with_a_reason(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    meal_activity: CareActivityRead,
    actor_user_id: uuid.UUID,
) -> None:
    result = record_activity_event(
        db_session,
        patient_id=registered_patient.patient.id,
        activity_id=meal_activity.id,
        occurred_on=_OCCURRED_ON,
        completed=False,
        capture=CaptureState.VALUE,
        detail={"reason": "not hungry"},
        call_id=None,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    assert result.completed is False
    assert result.detail == {"reason": "not hungry"}


def test_record_activity_event_refused_has_no_completion(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    meal_activity: CareActivityRead,
    actor_user_id: uuid.UUID,
) -> None:
    result = record_activity_event(
        db_session,
        patient_id=registered_patient.patient.id,
        activity_id=meal_activity.id,
        occurred_on=_OCCURRED_ON,
        completed=None,
        capture=CaptureState.REFUSED,
        detail={},
        call_id=None,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    assert result.completed is None
    assert result.capture is CaptureState.REFUSED


def test_record_activity_event_not_captured_has_no_completion(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    meal_activity: CareActivityRead,
    actor_user_id: uuid.UUID,
) -> None:
    result = record_activity_event(
        db_session,
        patient_id=registered_patient.patient.id,
        activity_id=meal_activity.id,
        occurred_on=_OCCURRED_ON,
        completed=None,
        capture=CaptureState.NOT_CAPTURED,
        detail={},
        call_id=None,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    assert result.completed is None
    assert result.capture is CaptureState.NOT_CAPTURED


def test_record_activity_event_writes_an_audit_row(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    meal_activity: CareActivityRead,
    actor_user_id: uuid.UUID,
) -> None:
    result = record_activity_event(
        db_session,
        patient_id=registered_patient.patient.id,
        activity_id=meal_activity.id,
        occurred_on=_OCCURRED_ON,
        completed=True,
        capture=CaptureState.VALUE,
        detail={},
        call_id=None,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    entry = db_session.execute(
        select(AuditLog).where(
            AuditLog.subject_table == "activity_events",
            AuditLog.subject_id == result.id,
            AuditLog.event_type == "activity_event.recorded",
        )
    ).scalar_one()
    assert entry.actor_kind == "patient"
    assert entry.after_value is not None
    assert entry.after_value["completed"] is True
