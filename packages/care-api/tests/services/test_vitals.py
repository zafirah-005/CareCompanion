"""VT-06: recording a voice-captured vital reading as an auditable three-state
fact. ``VitalsConfig`` is seeded directly via ``add_vitals_config`` first,
exactly as ``test_dose.py`` seeds Medication+MedicationSchedule before
exercising ``dose.py``.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import CaptureState
from care_api.db.models import AuditLog
from care_api.schemas.care_plan import VitalsConfigCreate, VitalsConfigRead
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.services.care_plan import add_vitals_config
from care_api.services.vitals import record_vital_reading

_REPORTED_AT = datetime.datetime(2026, 9, 6, 8, 0, tzinfo=datetime.UTC)


@pytest.fixture
def vitals_config(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> VitalsConfigRead:
    return add_vitals_config(
        db_session,
        VitalsConfigCreate(
            programme_id=registered_patient.programme.id,
            vital="bp_systolic",
            unit="mmHg",
            plausible_min=Decimal("90"),
            plausible_max=Decimal("140"),
        ),
        actor_user_id=actor_user_id,
    )


def test_record_vital_reading_with_a_confirmed_value(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    vitals_config: VitalsConfigRead,
    actor_user_id: uuid.UUID,
) -> None:
    result = record_vital_reading(
        db_session,
        patient_id=registered_patient.patient.id,
        vital=vitals_config.vital,
        capture=CaptureState.VALUE,
        value=Decimal("120"),
        confirmed_by_readback=True,
        reported_at=_REPORTED_AT,
        call_id=None,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    assert result.capture is CaptureState.VALUE
    assert result.value == Decimal("120")
    assert result.confirmed_by_readback is True
    assert result.reported_at == _REPORTED_AT


def test_record_vital_reading_writes_an_audit_row(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    vitals_config: VitalsConfigRead,
    actor_user_id: uuid.UUID,
) -> None:
    result = record_vital_reading(
        db_session,
        patient_id=registered_patient.patient.id,
        vital=vitals_config.vital,
        capture=CaptureState.VALUE,
        value=Decimal("120"),
        confirmed_by_readback=True,
        reported_at=_REPORTED_AT,
        call_id=None,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    entry = db_session.execute(
        select(AuditLog).where(
            AuditLog.subject_table == "vital_readings",
            AuditLog.subject_id == result.id,
            AuditLog.event_type == "vital_reading.recorded",
        )
    ).scalar_one()
    assert entry.actor_kind == "patient"
    assert entry.after_value is not None
    assert entry.after_value["capture"] == "value"


def test_record_vital_reading_with_refused_has_no_value(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    vitals_config: VitalsConfigRead,
    actor_user_id: uuid.UUID,
) -> None:
    result = record_vital_reading(
        db_session,
        patient_id=registered_patient.patient.id,
        vital=vitals_config.vital,
        capture=CaptureState.REFUSED,
        value=None,
        confirmed_by_readback=False,
        reported_at=_REPORTED_AT,
        call_id=None,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    assert result.capture is CaptureState.REFUSED
    assert result.value is None
    assert result.confirmed_by_readback is False


def test_record_vital_reading_with_not_captured_has_no_value(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    vitals_config: VitalsConfigRead,
    actor_user_id: uuid.UUID,
) -> None:
    result = record_vital_reading(
        db_session,
        patient_id=registered_patient.patient.id,
        vital=vitals_config.vital,
        capture=CaptureState.NOT_CAPTURED,
        value=None,
        confirmed_by_readback=False,
        reported_at=_REPORTED_AT,
        call_id=None,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    assert result.capture is CaptureState.NOT_CAPTURED
    assert result.value is None


def test_record_vital_reading_rejects_a_value_capture_with_no_value(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    vitals_config: VitalsConfigRead,
    actor_user_id: uuid.UUID,
) -> None:
    with pytest.raises(ValueError, match="non-None value"):
        record_vital_reading(
            db_session,
            patient_id=registered_patient.patient.id,
            vital=vitals_config.vital,
            capture=CaptureState.VALUE,
            value=None,
            confirmed_by_readback=False,
            reported_at=_REPORTED_AT,
            call_id=None,
            actor_kind="patient",
            actor_id=actor_user_id,
        )


def test_record_vital_reading_rejects_a_non_value_capture_with_a_value(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    vitals_config: VitalsConfigRead,
    actor_user_id: uuid.UUID,
) -> None:
    with pytest.raises(ValueError, match="requires value is None"):
        record_vital_reading(
            db_session,
            patient_id=registered_patient.patient.id,
            vital=vitals_config.vital,
            capture=CaptureState.NOT_CAPTURED,
            value=Decimal("120"),
            confirmed_by_readback=False,
            reported_at=_REPORTED_AT,
            call_id=None,
            actor_kind="patient",
            actor_id=actor_user_id,
        )


def test_record_vital_reading_rejects_a_refused_capture_marked_confirmed(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    vitals_config: VitalsConfigRead,
    actor_user_id: uuid.UUID,
) -> None:
    with pytest.raises(ValueError, match="confirmed_by_readback is False"):
        record_vital_reading(
            db_session,
            patient_id=registered_patient.patient.id,
            vital=vitals_config.vital,
            capture=CaptureState.REFUSED,
            value=None,
            confirmed_by_readback=True,
            reported_at=_REPORTED_AT,
            call_id=None,
            actor_kind="patient",
            actor_id=actor_user_id,
        )
