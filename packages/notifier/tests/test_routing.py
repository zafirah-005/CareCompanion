"""GV-02: pathway role -> consented recipient, or an honest None."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.orm import Session

from care_api.schemas.onboarding import PatientOnboardingResult
from notifier.routing import (
    CAREGIVER_ROLE,
    TREATING_DOCTOR_ROLE,
    UnknownPathwayRoleError,
    resolve_caregiver_for_daily_summary,
    resolve_recipient,
)


def test_caregiver_role_resolves_when_consented_and_authorised(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    consented_caregiver_id: uuid.UUID,
) -> None:
    recipient = resolve_recipient(
        db_session, patient_id=registered_patient.patient.id, role=CAREGIVER_ROLE
    )
    assert recipient is not None
    assert recipient.channel == "sms"
    assert recipient.caregiver_id == consented_caregiver_id
    assert recipient.to == "+919812345679"


def test_caregiver_role_is_none_without_disclosure_consent(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    from care_api.db.models import Caregiver

    db_session.add(
        Caregiver(
            patient_id=registered_patient.patient.id,
            full_name="No Consent",
            relationship="son",
            phone_e164="+919812345680",
            authorised_categories=["alerts"],
        )
    )
    db_session.flush()

    recipient = resolve_recipient(
        db_session, patient_id=registered_patient.patient.id, role=CAREGIVER_ROLE
    )
    assert recipient is None


def test_caregiver_role_is_none_when_not_authorised_for_alerts(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    from care_api.db.enums import ConsentPurpose, ConsentState
    from care_api.db.models import Caregiver, Consent

    db_session.add(
        Consent(
            patient_id=registered_patient.patient.id,
            purpose=ConsentPurpose.CAREGIVER_DISCLOSURE,
            state=ConsentState.GRANTED,
            notice_version="dpdp-v1",
            notice_language="mr",
        )
    )
    db_session.add(
        Caregiver(
            patient_id=registered_patient.patient.id,
            full_name="Medication Only",
            relationship="son",
            phone_e164="+919812345681",
            authorised_categories=["medication_adherence"],
        )
    )
    db_session.flush()

    recipient = resolve_recipient(
        db_session, patient_id=registered_patient.patient.id, role=CAREGIVER_ROLE
    )
    assert recipient is None


def test_caregiver_role_prefers_the_primary_caregiver(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    consented_caregiver_id: uuid.UUID,
) -> None:
    from care_api.db.models import Caregiver

    # A second, non-primary, also-authorised caregiver — the primary one wins.
    db_session.add(
        Caregiver(
            patient_id=registered_patient.patient.id,
            full_name="Secondary",
            relationship="son",
            phone_e164="+919812345682",
            authorised_categories=["alerts"],
            is_primary=False,
        )
    )
    db_session.flush()

    recipient = resolve_recipient(
        db_session, patient_id=registered_patient.patient.id, role=CAREGIVER_ROLE
    )
    assert recipient is not None
    assert recipient.caregiver_id == consented_caregiver_id


def test_treating_doctor_role_resolves_when_assigned(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    treating_doctor_id: uuid.UUID,
) -> None:
    recipient = resolve_recipient(
        db_session, patient_id=registered_patient.patient.id, role=TREATING_DOCTOR_ROLE
    )
    assert recipient is not None
    assert recipient.channel == "dashboard"
    assert recipient.user_id == treating_doctor_id


def test_treating_doctor_role_is_none_when_unassigned(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    recipient = resolve_recipient(
        db_session, patient_id=registered_patient.patient.id, role=TREATING_DOCTOR_ROLE
    )
    assert recipient is None


def test_unknown_role_raises(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    with pytest.raises(UnknownPathwayRoleError):
        resolve_recipient(
            db_session, patient_id=registered_patient.patient.id, role="on_call_nurse"
        )


def test_daily_summary_resolves_only_the_authorised_subset_of_categories(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    from care_api.db.enums import ConsentPurpose, ConsentState
    from care_api.db.models import Caregiver, Consent

    db_session.add(
        Consent(
            patient_id=registered_patient.patient.id,
            purpose=ConsentPurpose.CAREGIVER_DISCLOSURE,
            state=ConsentState.GRANTED,
            notice_version="dpdp-v1",
            notice_language="mr",
        )
    )
    caregiver = Caregiver(
        patient_id=registered_patient.patient.id,
        full_name="Meena Patil",
        relationship="daughter",
        phone_e164="+919812345679",
        authorised_categories=["medication", "alerts"],
        is_primary=True,
    )
    db_session.add(caregiver)
    db_session.flush()

    recipient = resolve_caregiver_for_daily_summary(
        db_session,
        registered_patient.patient.id,
        categories=("medication", "vitals", "symptoms", "appointments"),
    )

    assert recipient is not None
    assert recipient.caregiver_id == caregiver.id
    # "alerts" was authorised but wasn't asked for; "vitals" was asked for but
    # not authorised — the result is the intersection, never either input alone.
    assert recipient.authorised_categories == frozenset({"medication"})


def test_daily_summary_is_none_without_disclosure_consent(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    from care_api.db.models import Caregiver

    db_session.add(
        Caregiver(
            patient_id=registered_patient.patient.id,
            full_name="No Consent",
            relationship="son",
            phone_e164="+919812345680",
            authorised_categories=["medication"],
        )
    )
    db_session.flush()

    recipient = resolve_caregiver_for_daily_summary(
        db_session, registered_patient.patient.id, categories=("medication",)
    )
    assert recipient is None


def test_daily_summary_is_none_when_authorised_for_none_of_the_requested_categories(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    consented_caregiver_id: uuid.UUID,
) -> None:
    # consented_caregiver_id is authorised for "alerts" only.
    recipient = resolve_caregiver_for_daily_summary(
        db_session,
        registered_patient.patient.id,
        categories=("medication", "vitals", "symptoms", "appointments"),
    )
    assert recipient is None


def test_caregiver_role_is_none_for_a_patient_with_no_caregivers(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    from care_api.db.enums import ConsentPurpose, ConsentState
    from care_api.db.models import Consent

    db_session.add(
        Consent(
            patient_id=registered_patient.patient.id,
            purpose=ConsentPurpose.CAREGIVER_DISCLOSURE,
            state=ConsentState.GRANTED,
            notice_version="dpdp-v1",
            notice_language="mr",
        )
    )
    db_session.flush()

    recipient = resolve_recipient(
        db_session, patient_id=registered_patient.patient.id, role=CAREGIVER_ROLE
    )
    assert recipient is None
