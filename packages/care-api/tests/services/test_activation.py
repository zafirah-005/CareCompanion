"""ON-06: a programme cannot activate until care plan, contact number and
consent are all complete.
"""

from __future__ import annotations

import datetime
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import ConsentPurpose, ConsentState, ProgrammeStatus
from care_api.db.models import AuditLog, CareProgramme, Patient
from care_api.schemas.care_plan import (
    AppointmentCreate,
    CareActivityCreate,
    MedicationCreate,
    MedicationScheduleCreate,
    VitalsConfigCreate,
)
from care_api.schemas.consent import ConsentCreate
from care_api.schemas.onboarding import CaregiverCreate, PatientOnboardingResult
from care_api.services.activation import (
    activate_programme,
    check_activation_readiness,
)
from care_api.services.care_plan import (
    ACTIVITY_KINDS,
    CARE_PLAN_COMPONENTS,
    add_appointment,
    add_care_activity,
    add_medication,
    add_medication_schedule,
    add_vitals_config,
    set_activated_components,
)
from care_api.services.caregivers import register_caregiver
from care_api.services.consent import capture_consent
from care_api.services.errors import ActivationBlockedError, NotFoundError, ProgrammeNotDraftError

_NOTICE = {"notice_version": "dpdp-v1", "notice_language": "mr"}


def _grant(patient_id: uuid.UUID, purpose: ConsentPurpose) -> ConsentCreate:
    return ConsentCreate(
        patient_id=patient_id, purpose=purpose, state=ConsentState.GRANTED, **_NOTICE
    )


@pytest.fixture
def complete_care_plan(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> PatientOnboardingResult:
    """``registered_patient`` with one real row per care-plan component, all
    activated. Isolates consent-only assertions from the care-plan dimension."""
    programme_id = registered_patient.programme.id
    medication = add_medication(
        db_session,
        MedicationCreate(programme_id=programme_id, name="Aspirin"),
        actor_user_id=actor_user_id,
    )
    add_medication_schedule(
        db_session,
        medication.id,
        MedicationScheduleCreate(
            medication_id=medication.id,
            quantity="1 tablet",
            times_of_day=[datetime.time(8, 0)],
            effective_from=datetime.date(2026, 9, 1),
        ),
        actor_user_id=actor_user_id,
    )
    for kind in ACTIVITY_KINDS:
        add_care_activity(
            db_session,
            CareActivityCreate(programme_id=programme_id, kind=kind, target={}),
            actor_user_id=actor_user_id,
        )
    add_vitals_config(
        db_session,
        VitalsConfigCreate(
            programme_id=programme_id, vital="spo2", unit="%", plausible_min=90, plausible_max=100
        ),
        actor_user_id=actor_user_id,
    )
    add_appointment(
        db_session,
        AppointmentCreate(
            programme_id=programme_id,
            kind="follow_up",
            scheduled_for=datetime.datetime(2026, 9, 20, tzinfo=datetime.UTC),
        ),
        actor_user_id=actor_user_id,
    )
    set_activated_components(
        db_session, programme_id, sorted(CARE_PLAN_COMPONENTS), actor_user_id=actor_user_id
    )
    return registered_patient


# --------------------------------------------------------------------------- #
# Care plan
# --------------------------------------------------------------------------- #


def test_readiness_flags_no_activated_components_on06(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    readiness = check_activation_readiness(db_session, registered_patient.programme.id)
    assert readiness.has_activated_components is False
    assert readiness.ready is False


def test_readiness_flags_every_activated_component_with_no_data_on06(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    programme_id = registered_patient.programme.id
    set_activated_components(
        db_session, programme_id, sorted(CARE_PLAN_COMPONENTS), actor_user_id=actor_user_id
    )

    readiness = check_activation_readiness(db_session, programme_id)

    assert readiness.has_activated_components is True
    assert readiness.missing_care_plan_components == sorted(CARE_PLAN_COMPONENTS)
    assert readiness.ready is False


def test_readiness_clears_once_every_activated_component_has_data_on06(
    db_session: Session, complete_care_plan: PatientOnboardingResult
) -> None:
    readiness = check_activation_readiness(db_session, complete_care_plan.programme.id)
    assert readiness.missing_care_plan_components == []


def test_readiness_requires_a_current_medication_schedule_md09(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    programme_id = registered_patient.programme.id
    # A medication with NO schedule doesn't count — MD-09 needs a *current* one.
    add_medication(
        db_session,
        MedicationCreate(programme_id=programme_id, name="Aspirin"),
        actor_user_id=actor_user_id,
    )
    set_activated_components(db_session, programme_id, ["medication"], actor_user_id=actor_user_id)

    readiness = check_activation_readiness(db_session, programme_id)
    assert readiness.missing_care_plan_components == ["medication"]


# --------------------------------------------------------------------------- #
# Contact number
# --------------------------------------------------------------------------- #


def test_readiness_flags_a_blank_contact_number_on06(
    db_session: Session, facility_id: uuid.UUID
) -> None:
    # NOT NULL allows an empty string — only the format check (ON-01) catches this.
    # Bypass PatientCreate's validator by building the ORM row directly, simulating
    # a pre-existing/legacy row that predates the format check.
    patient = Patient(
        facility_id=facility_id, full_name="Blank Phone", phone_e164="", preferred_language="en"
    )
    db_session.add(patient)
    db_session.flush()
    programme = CareProgramme(
        patient_id=patient.id,
        starts_on=datetime.date(2026, 9, 1),
        ends_on=datetime.date(2026, 10, 1),
    )
    db_session.add(programme)
    db_session.flush()

    readiness = check_activation_readiness(db_session, programme.id)
    assert readiness.contact_number_complete is False


# --------------------------------------------------------------------------- #
# Consent
# --------------------------------------------------------------------------- #


def test_readiness_requires_voice_contact_and_data_processing_on06(
    db_session: Session, complete_care_plan: PatientOnboardingResult
) -> None:
    readiness = check_activation_readiness(db_session, complete_care_plan.programme.id)
    assert set(readiness.missing_consent_purposes) >= {
        ConsentPurpose.VOICE_CONTACT,
        ConsentPurpose.DATA_PROCESSING,
    }


def test_readiness_requires_call_recording_by_default_on06(
    db_session: Session, complete_care_plan: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    pid = complete_care_plan.patient.id
    for purpose in (ConsentPurpose.VOICE_CONTACT, ConsentPurpose.DATA_PROCESSING):
        capture_consent(db_session, _grant(pid, purpose), actor_user_id=actor_user_id)

    readiness = check_activation_readiness(db_session, complete_care_plan.programme.id)
    assert ConsentPurpose.CALL_RECORDING in readiness.missing_consent_purposes


def test_readiness_does_not_require_call_recording_when_opted_out_on06(
    db_session: Session, complete_care_plan: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    programme = db_session.get(CareProgramme, complete_care_plan.programme.id)
    assert programme is not None
    programme.call_config = {"recording_enabled": False}
    db_session.flush()

    pid = complete_care_plan.patient.id
    for purpose in (ConsentPurpose.VOICE_CONTACT, ConsentPurpose.DATA_PROCESSING):
        capture_consent(db_session, _grant(pid, purpose), actor_user_id=actor_user_id)

    readiness = check_activation_readiness(db_session, complete_care_plan.programme.id)
    assert ConsentPurpose.CALL_RECORDING not in readiness.missing_consent_purposes


def test_readiness_does_not_require_caregiver_disclosure_without_a_caregiver_on06(
    db_session: Session, complete_care_plan: PatientOnboardingResult
) -> None:
    readiness = check_activation_readiness(db_session, complete_care_plan.programme.id)
    assert ConsentPurpose.CAREGIVER_DISCLOSURE not in readiness.missing_consent_purposes


def test_readiness_requires_caregiver_disclosure_once_a_caregiver_is_registered_on06(
    db_session: Session, complete_care_plan: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    register_caregiver(
        db_session,
        CaregiverCreate(
            patient_id=complete_care_plan.patient.id,
            full_name="Son",
            relationship="son",
            phone_e164="+919812345679",
        ),
        actor_user_id=actor_user_id,
    )
    readiness = check_activation_readiness(db_session, complete_care_plan.programme.id)
    assert ConsentPurpose.CAREGIVER_DISCLOSURE in readiness.missing_consent_purposes


def test_readiness_ignores_a_since_withdrawn_grant_on06(
    db_session: Session, complete_care_plan: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    """A withdrawal never updates the granted row (PL-04) — the readiness check
    must look at the *latest* row per purpose, not "any granted row exists"."""
    pid = complete_care_plan.patient.id
    capture_consent(
        db_session, _grant(pid, ConsentPurpose.VOICE_CONTACT), actor_user_id=actor_user_id
    )
    capture_consent(
        db_session,
        ConsentCreate(
            patient_id=pid,
            purpose=ConsentPurpose.VOICE_CONTACT,
            state=ConsentState.WITHDRAWN,
            **_NOTICE,
        ),
        actor_user_id=actor_user_id,
    )

    readiness = check_activation_readiness(db_session, complete_care_plan.programme.id)
    assert ConsentPurpose.VOICE_CONTACT in readiness.missing_consent_purposes


# --------------------------------------------------------------------------- #
# activate_programme
# --------------------------------------------------------------------------- #


def _grant_minimum_consent(
    session: Session, patient_id: uuid.UUID, actor_user_id: uuid.UUID
) -> None:
    for purpose in (
        ConsentPurpose.VOICE_CONTACT,
        ConsentPurpose.DATA_PROCESSING,
        ConsentPurpose.CALL_RECORDING,
    ):
        capture_consent(session, _grant(patient_id, purpose), actor_user_id=actor_user_id)


def test_activate_programme_succeeds_when_everything_is_complete_on06(
    db_session: Session, complete_care_plan: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    _grant_minimum_consent(db_session, complete_care_plan.patient.id, actor_user_id)

    activated = activate_programme(
        db_session, complete_care_plan.programme.id, actor_user_id=actor_user_id
    )

    assert activated.status is ProgrammeStatus.ACTIVE
    assert activated.activated_at is not None

    entry = db_session.execute(
        select(AuditLog).where(
            AuditLog.subject_table == "care_programmes",
            AuditLog.subject_id == activated.id,
            AuditLog.event_type == "care_programme.activated",
        )
    ).scalar_one()
    assert entry.before_value is not None and entry.before_value["status"] == "draft"
    assert entry.after_value is not None and entry.after_value["status"] == "active"


def test_activate_programme_is_blocked_and_lists_what_is_missing_on06(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(ActivationBlockedError) as exc_info:
        activate_programme(db_session, registered_patient.programme.id, actor_user_id=actor_user_id)

    readiness = exc_info.value.readiness
    assert readiness.ready is False
    assert readiness.has_activated_components is False
    assert ConsentPurpose.VOICE_CONTACT in readiness.missing_consent_purposes


def test_activate_already_active_programme_is_rejected(
    db_session: Session, complete_care_plan: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    _grant_minimum_consent(db_session, complete_care_plan.patient.id, actor_user_id)
    activate_programme(db_session, complete_care_plan.programme.id, actor_user_id=actor_user_id)

    with pytest.raises(ProgrammeNotDraftError):
        activate_programme(db_session, complete_care_plan.programme.id, actor_user_id=actor_user_id)


def test_check_activation_readiness_for_an_unknown_programme_is_not_found(
    db_session: Session,
) -> None:
    with pytest.raises(NotFoundError):
        check_activation_readiness(db_session, uuid.uuid4())


def test_activate_programme_for_an_unknown_programme_is_not_found(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(NotFoundError):
        activate_programme(db_session, uuid.uuid4(), actor_user_id=actor_user_id)
