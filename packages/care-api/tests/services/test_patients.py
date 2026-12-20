"""ON-01: patient registration — demographics, contact, diagnosis, programme
duration and preferred language, plus the audit trail (GV-03..05).
"""

from __future__ import annotations

import datetime
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import LanguageCode, ProgrammeStatus
from care_api.db.models import AuditLog
from care_api.schemas.onboarding import PatientOnboardingCreate, PatientOnboardingResult
from care_api.services.errors import ForbiddenError, NotFoundError
from care_api.services.patients import register_patient, update_preferred_language


def test_register_patient_captures_demographics_contact_diagnosis_language_on01(
    db_session: Session, facility_id: uuid.UUID, actor_user_id: uuid.UUID
) -> None:
    payload = PatientOnboardingCreate(
        facility_id=facility_id,
        full_name="Asha Patil",
        phone_e164="+919812345678",
        preferred_language=LanguageCode.MARATHI,
        date_of_birth=datetime.date(1958, 3, 12),
        diagnosis="post-CABG recovery",
        discharged_on=datetime.date(2026, 8, 30),
        starts_on=datetime.date(2026, 9, 1),
        ends_on=datetime.date(2026, 10, 1),
    )

    result = register_patient(
        db_session, payload, actor_user_id=actor_user_id, actor_facility_id=facility_id
    )

    assert result.patient.full_name == "Asha Patil"
    assert result.patient.phone_e164 == "+919812345678"
    assert result.patient.preferred_language is LanguageCode.MARATHI
    assert result.patient.date_of_birth == datetime.date(1958, 3, 12)
    assert result.patient.diagnosis == "post-CABG recovery"
    assert result.patient.discharged_on == datetime.date(2026, 8, 30)
    assert result.patient.facility_id == facility_id


def test_register_patient_creates_a_draft_programme_with_the_stated_duration_on01(
    db_session: Session, facility_id: uuid.UUID, actor_user_id: uuid.UUID
) -> None:
    payload = PatientOnboardingCreate(
        facility_id=facility_id,
        full_name="B",
        phone_e164="+919812345001",
        preferred_language="hi",
        starts_on=datetime.date(2026, 9, 1),
        ends_on=datetime.date(2026, 10, 15),
    )

    result: PatientOnboardingResult = register_patient(
        db_session, payload, actor_user_id=actor_user_id, actor_facility_id=facility_id
    )

    assert result.programme.status is ProgrammeStatus.DRAFT
    assert result.programme.starts_on == datetime.date(2026, 9, 1)
    assert result.programme.ends_on == datetime.date(2026, 10, 15)
    assert result.programme.patient_id == result.patient.id
    assert result.programme.activated_at is None


def test_register_patient_writes_audit_log_for_both_rows_gv03(
    db_session: Session, facility_id: uuid.UUID, actor_user_id: uuid.UUID
) -> None:
    payload = PatientOnboardingCreate(
        facility_id=facility_id,
        full_name="C",
        phone_e164="+919812345002",
        preferred_language="en",
        starts_on=datetime.date(2026, 9, 1),
        ends_on=datetime.date(2026, 10, 1),
    )

    result = register_patient(
        db_session, payload, actor_user_id=actor_user_id, actor_facility_id=facility_id
    )

    # Two rows were created by one call -> two audit rows. occurred_at is
    # transaction-time in Postgres (constant across this whole test), so `id`
    # (monotonic per INSERT) is the only reliable insertion-order key.
    events = db_session.execute(
        select(AuditLog.event_type, AuditLog.subject_table, AuditLog.subject_id, AuditLog.actor_id)
        .where(AuditLog.patient_id == result.patient.id)
        .order_by(AuditLog.id)
    ).all()

    assert [(e.event_type, e.subject_table, e.subject_id) for e in events] == [
        ("patient.registered", "patients", result.patient.id),
        ("care_programme.created", "care_programmes", result.programme.id),
    ]
    assert all(e.actor_id == actor_user_id for e in events)


def test_register_patient_for_an_unknown_facility_is_not_found(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    payload = PatientOnboardingCreate(
        facility_id=uuid.uuid4(),
        full_name="D",
        phone_e164="+919812345003",
        preferred_language="mr",
        starts_on=datetime.date(2026, 9, 1),
        ends_on=datetime.date(2026, 10, 1),
    )
    with pytest.raises(NotFoundError):
        register_patient(
            db_session, payload, actor_user_id=actor_user_id, actor_facility_id=uuid.uuid4()
        )


def test_register_patient_into_a_facility_other_than_the_actors_own_is_forbidden_db05(
    db_session: Session, facility_id: uuid.UUID, actor_user_id: uuid.UUID
) -> None:
    payload = PatientOnboardingCreate(
        facility_id=facility_id,
        full_name="E",
        phone_e164="+919812345004",
        preferred_language="mr",
        starts_on=datetime.date(2026, 9, 1),
        ends_on=datetime.date(2026, 10, 1),
    )
    with pytest.raises(ForbiddenError):
        register_patient(
            db_session, payload, actor_user_id=actor_user_id, actor_facility_id=uuid.uuid4()
        )


# --------------------------------------------------------------------------- #
# update_preferred_language — CV-12: persisting a mid-call switch as default
# --------------------------------------------------------------------------- #


def test_update_preferred_language_changes_the_stored_value(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    assert registered_patient.patient.preferred_language is LanguageCode.MARATHI

    result = update_preferred_language(
        db_session,
        registered_patient.patient.id,
        language=LanguageCode.HINDI,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    assert result.preferred_language is LanguageCode.HINDI


def test_update_preferred_language_writes_an_audit_row_with_patient_actor_kind_cv12(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    update_preferred_language(
        db_session,
        registered_patient.patient.id,
        language=LanguageCode.ENGLISH,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    event = db_session.execute(
        select(AuditLog).where(
            AuditLog.patient_id == registered_patient.patient.id,
            AuditLog.event_type == "patient.preferred_language_changed",
        )
    ).scalar_one()

    assert event.actor_kind == "patient"
    assert event.actor_id == actor_user_id
    assert event.subject_table == "patients"
    assert event.subject_id == registered_patient.patient.id
    assert event.before_value is not None
    assert event.before_value["preferred_language"] == "mr"
    assert event.after_value is not None
    assert event.after_value["preferred_language"] == "en"


def test_update_preferred_language_for_an_unknown_patient_is_not_found(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(NotFoundError):
        update_preferred_language(
            db_session,
            uuid.uuid4(),
            language=LanguageCode.HINDI,
            actor_kind="patient",
            actor_id=actor_user_id,
        )
