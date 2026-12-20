"""No-database checks on the Pydantic v2 schema layer."""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from care_api import schemas
from care_api.db.enums import ConsentPurpose, ConsentState, LanguageCode


def test_patient_create_coerces_language_enum() -> None:
    patient = schemas.PatientCreate(
        facility_id=uuid.uuid4(),
        full_name="Asha Patil",
        phone_e164="+919812345678",
        preferred_language="mr",
    )
    assert patient.preferred_language is LanguageCode.MARATHI


def test_patient_create_rejects_unknown_language() -> None:
    with pytest.raises(ValidationError):
        schemas.PatientCreate(
            facility_id=uuid.uuid4(),
            full_name="X",
            phone_e164="+91",
            preferred_language="fr",
        )


def test_input_models_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        schemas.FacilityCreate(name="Clinic", extra_column="oops")


def test_consent_create_is_single_purpose() -> None:
    payload = schemas.ConsentCreate(
        patient_id=uuid.uuid4(),
        purpose="caregiver_disclosure",
        state="granted",
        notice_version="dpdp-v1",
        notice_language="hi",
    )
    assert payload.purpose is ConsentPurpose.CAREGIVER_DISCLOSURE
    assert payload.state is ConsentState.GRANTED


def test_medication_schedule_keeps_quantity_verbatim_and_times_typed() -> None:
    sched = schemas.MedicationScheduleCreate(
        medication_id=uuid.uuid4(),
        quantity="1 tablet",
        times_of_day=["08:00", "20:00"],
        effective_from="2026-09-01",
    )
    assert sched.quantity == "1 tablet"
    assert sched.times_of_day == [datetime.time(8, 0), datetime.time(20, 0)]
    assert sched.deferral_window_minutes == 60  # clinical default, not computed


def test_vitals_config_uses_decimal_bounds() -> None:
    cfg = schemas.VitalsConfigCreate(
        programme_id=uuid.uuid4(), vital="spo2", unit="%", plausible_min=70, plausible_max=100
    )
    assert cfg.plausible_min == Decimal("70")


def test_read_model_builds_from_orm_like_object() -> None:
    row = SimpleNamespace(
        id=uuid.uuid4(),
        facility_id=uuid.uuid4(),
        full_name="Dr Rao",
        role="clinician",
        email=None,
        is_active=True,
        created_at=datetime.datetime(2026, 8, 31, tzinfo=datetime.UTC),
    )
    user = schemas.UserRead.model_validate(row)
    assert user.role == "clinician"
    assert user.is_active is True


def test_vital_reading_read_keeps_capture_state_alongside_value() -> None:
    # VT-05: a Read model must not let a caller ignore `capture`.
    row = SimpleNamespace(
        id=uuid.uuid4(),
        patient_id=uuid.uuid4(),
        vital="spo2",
        capture="not_captured",
        value=None,
        confirmed_by_readback=False,
        reported_at=datetime.datetime(2026, 8, 31, tzinfo=datetime.UTC),
        call_id=None,
        created_at=datetime.datetime(2026, 8, 31, tzinfo=datetime.UTC),
    )
    reading = schemas.VitalReadingRead.model_validate(row)
    assert reading.capture.value == "not_captured"
    assert reading.value is None


def test_audit_log_read_has_integer_id_and_no_created_at() -> None:
    fields = schemas.AuditLogRead.model_fields
    assert fields["id"].annotation is int
    assert "created_at" not in fields  # audit rows use occurred_at
    assert "occurred_at" in fields
