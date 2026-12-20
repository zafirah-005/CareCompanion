"""ON-03: caregiver register — relationship and patient authorisation (GV-02)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.models import AuditLog
from care_api.schemas.onboarding import CaregiverCreate, PatientOnboardingResult
from care_api.services.caregivers import register_caregiver
from care_api.services.errors import NotFoundError


def test_register_caregiver_captures_relationship_and_authorisation_on03(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    payload = CaregiverCreate(
        patient_id=registered_patient.patient.id,
        full_name="Sunil Patil",
        relationship="son",
        phone_e164="+919812345679",
        authorised_categories=["medication_adherence", "appointments"],
        is_primary=True,
    )

    caregiver = register_caregiver(db_session, payload, actor_user_id=actor_user_id)

    assert caregiver.relationship == "son"
    # GV-02: exactly what was granted — never widened to "all".
    assert caregiver.authorised_categories == ["medication_adherence", "appointments"]
    assert caregiver.is_primary is True
    assert caregiver.patient_id == registered_patient.patient.id


def test_register_caregiver_defaults_to_no_authorised_categories_gv02(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    payload = CaregiverCreate(
        patient_id=registered_patient.patient.id,
        full_name="Meera Patil",
        relationship="daughter",
        phone_e164="+919812345680",
    )

    caregiver = register_caregiver(db_session, payload, actor_user_id=actor_user_id)

    assert caregiver.authorised_categories == []
    assert caregiver.is_primary is False


def test_register_caregiver_writes_audit_log_gv03(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    payload = CaregiverCreate(
        patient_id=registered_patient.patient.id,
        full_name="Sunil Patil",
        relationship="son",
        phone_e164="+919812345679",
    )

    caregiver = register_caregiver(db_session, payload, actor_user_id=actor_user_id)

    entry = db_session.execute(
        select(AuditLog).where(
            AuditLog.subject_table == "caregivers", AuditLog.subject_id == caregiver.id
        )
    ).scalar_one()
    assert entry.event_type == "caregiver.registered"
    assert entry.actor_id == actor_user_id
    assert entry.patient_id == registered_patient.patient.id
    assert entry.after_value is not None
    assert entry.after_value["relationship"] == "son"


def test_register_caregiver_for_an_unknown_patient_is_not_found(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    payload = CaregiverCreate(
        patient_id=uuid.uuid4(), full_name="X", relationship="son", phone_e164="+919812345679"
    )
    with pytest.raises(NotFoundError):
        register_caregiver(db_session, payload, actor_user_id=actor_user_id)
