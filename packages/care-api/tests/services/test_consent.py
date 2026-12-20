"""ON-04: per-purpose consent capture. PL-04: withdrawal, then re-grant.

``consents`` holds exactly one CURRENT-state row per (patient, purpose) — see
services/consent.py. The historical trail (grant -> withdraw -> re-grant, ...)
lives in audit_log (GV-04), not in extra consents rows.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from care_api.db.enums import ConsentPurpose, ConsentState, ProgrammeStatus
from care_api.db.models import AuditLog, CareProgramme, Consent, Notification
from care_api.schemas.consent import ConsentCreate
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.services.consent import capture_consent
from care_api.services.errors import ConsentAlreadyGrantedError, NotFoundError


def _grant(patient_id: uuid.UUID, purpose: ConsentPurpose) -> ConsentCreate:
    return ConsentCreate(
        patient_id=patient_id,
        purpose=purpose,
        state=ConsentState.GRANTED,
        notice_version="dpdp-v1",
        notice_language="mr",
    )


def _withdraw(patient_id: uuid.UUID, purpose: ConsentPurpose) -> ConsentCreate:
    return ConsentCreate(
        patient_id=patient_id,
        purpose=purpose,
        state=ConsentState.WITHDRAWN,
        notice_version="dpdp-v1",
        notice_language="mr",
    )


def test_capture_consent_grants_one_purpose_on04(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    consent = capture_consent(
        db_session,
        _grant(registered_patient.patient.id, ConsentPurpose.VOICE_CONTACT),
        actor_user_id=actor_user_id,
    )

    assert consent.purpose is ConsentPurpose.VOICE_CONTACT
    assert consent.state is ConsentState.GRANTED
    assert consent.patient_id == registered_patient.patient.id


def test_capture_consent_rejects_a_second_grant_for_the_same_purpose_on04(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    pid = registered_patient.patient.id
    capture_consent(
        db_session, _grant(pid, ConsentPurpose.DATA_PROCESSING), actor_user_id=actor_user_id
    )

    with pytest.raises(ConsentAlreadyGrantedError, match="data_processing"):
        capture_consent(
            db_session, _grant(pid, ConsentPurpose.DATA_PROCESSING), actor_user_id=actor_user_id
        )

    # Rejected before any write is attempted — the session is unaffected.
    count = db_session.execute(
        select(func.count()).select_from(Consent).where(Consent.patient_id == pid)
    ).scalar_one()
    assert count == 1


def test_withdraw_then_regrant_updates_the_same_row_pl04(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    pid = registered_patient.patient.id
    granted = capture_consent(
        db_session, _grant(pid, ConsentPurpose.CALL_RECORDING), actor_user_id=actor_user_id
    )

    withdrawn = capture_consent(
        db_session, _withdraw(pid, ConsentPurpose.CALL_RECORDING), actor_user_id=actor_user_id
    )
    assert withdrawn.id == granted.id  # same row, updated in place
    assert withdrawn.state is ConsentState.WITHDRAWN

    # Re-granting after a withdrawal is allowed — only granted -> granted is refused.
    regranted = capture_consent(
        db_session, _grant(pid, ConsentPurpose.CALL_RECORDING), actor_user_id=actor_user_id
    )
    assert regranted.id == granted.id
    assert regranted.state is ConsentState.GRANTED

    # Exactly one row for this (patient, purpose) — ever.
    count = db_session.execute(
        select(func.count())
        .select_from(Consent)
        .where(Consent.patient_id == pid, Consent.purpose == ConsentPurpose.CALL_RECORDING)
    ).scalar_one()
    assert count == 1


def test_capture_consent_writes_audit_log_with_before_and_after_gv04(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    pid = registered_patient.patient.id
    granted = capture_consent(
        db_session, _grant(pid, ConsentPurpose.VOICE_CONTACT), actor_user_id=actor_user_id
    )
    capture_consent(
        db_session, _withdraw(pid, ConsentPurpose.VOICE_CONTACT), actor_user_id=actor_user_id
    )
    capture_consent(
        db_session, _grant(pid, ConsentPurpose.VOICE_CONTACT), actor_user_id=actor_user_id
    )

    entries = (
        db_session.execute(
            select(AuditLog)
            .where(
                AuditLog.subject_table == "consents",
                AuditLog.subject_id == granted.id,
                AuditLog.event_type.startswith("consent."),
            )
            .order_by(AuditLog.id)
        )
        .scalars()
        .all()
    )

    assert [e.event_type for e in entries] == [
        "consent.granted",
        "consent.withdrawn",
        "consent.granted",
    ]
    assert entries[0].before_value is None  # first row for this purpose: a creation, no "before"
    assert entries[1].before_value is not None and entries[1].before_value["state"] == "granted"
    assert entries[1].after_value is not None and entries[1].after_value["state"] == "withdrawn"
    assert all(e.actor_id == actor_user_id for e in entries)


def test_capture_consent_for_an_unknown_patient_is_not_found(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(NotFoundError):
        capture_consent(
            db_session,
            _grant(uuid.uuid4(), ConsentPurpose.VOICE_CONTACT),
            actor_user_id=actor_user_id,
        )


# --------------------------------------------------------------------------- #
# 4.3: withdrawal effects — confirmation, retention, programme cascade
# --------------------------------------------------------------------------- #


def _activate(db_session: Session, programme_id: uuid.UUID) -> None:
    programme = db_session.get(CareProgramme, programme_id)
    assert programme is not None
    programme.status = ProgrammeStatus.ACTIVE
    db_session.flush()


def test_withdrawal_sends_an_sms_confirmation_to_the_patient(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    pid = registered_patient.patient.id
    capture_consent(
        db_session, _grant(pid, ConsentPurpose.CALL_RECORDING), actor_user_id=actor_user_id
    )
    capture_consent(
        db_session, _withdraw(pid, ConsentPurpose.CALL_RECORDING), actor_user_id=actor_user_id
    )

    notification = db_session.execute(
        select(Notification).where(Notification.patient_id == pid, Notification.channel == "sms")
    ).scalar_one()
    assert "call_recording" in notification.body
    assert notification.delivered_at is not None

    audit_entry = db_session.execute(
        select(AuditLog).where(
            AuditLog.event_type == "notification.consent_withdrawal_confirmed",
            AuditLog.subject_id == notification.id,
        )
    ).scalar_one()
    assert audit_entry.patient_id == pid


def test_withdrawal_audits_a_retention_decision(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    """No retention-days policy is configured for anything but
    call_recording (RECORDINGS_RETENTION_DAYS) — every purpose defaults to
    retained, never a guessed erasure."""
    pid = registered_patient.patient.id
    granted = capture_consent(
        db_session, _grant(pid, ConsentPurpose.DATA_PROCESSING), actor_user_id=actor_user_id
    )
    capture_consent(
        db_session, _withdraw(pid, ConsentPurpose.DATA_PROCESSING), actor_user_id=actor_user_id
    )

    entry = db_session.execute(
        select(AuditLog).where(
            AuditLog.subject_table == "consents",
            AuditLog.subject_id == granted.id,
            AuditLog.event_type == "retention.retained_pending_policy",
        )
    ).scalar_one()
    assert entry.after_value is not None
    assert entry.after_value["purpose"] == "data_processing"
    assert entry.after_value["erase_after"] is None


@pytest.mark.parametrize("purpose", [ConsentPurpose.VOICE_CONTACT, ConsentPurpose.DATA_PROCESSING])
def test_withdrawing_an_always_required_purpose_ends_the_active_programme(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    actor_user_id: uuid.UUID,
    purpose: ConsentPurpose,
) -> None:
    pid = registered_patient.patient.id
    programme_id = registered_patient.programme.id
    capture_consent(db_session, _grant(pid, purpose), actor_user_id=actor_user_id)
    _activate(db_session, programme_id)

    capture_consent(db_session, _withdraw(pid, purpose), actor_user_id=actor_user_id)

    programme = db_session.get(CareProgramme, programme_id)
    assert programme is not None
    assert programme.status is ProgrammeStatus.WITHDRAWN
    assert programme.withdrawn_at is not None


def test_withdrawing_caregiver_disclosure_does_not_end_the_active_programme(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    """Only voice_contact/data_processing are unconditionally required to
    place a call at all — caregiver_disclosure withdrawal already stops
    caregiver notifications on its own (notifier.routing re-checks consent
    fresh at send time), with no need to end the programme itself."""
    pid = registered_patient.patient.id
    programme_id = registered_patient.programme.id
    capture_consent(
        db_session, _grant(pid, ConsentPurpose.CAREGIVER_DISCLOSURE), actor_user_id=actor_user_id
    )
    _activate(db_session, programme_id)

    capture_consent(
        db_session, _withdraw(pid, ConsentPurpose.CAREGIVER_DISCLOSURE), actor_user_id=actor_user_id
    )

    programme = db_session.get(CareProgramme, programme_id)
    assert programme is not None
    assert programme.status is ProgrammeStatus.ACTIVE


def test_withdrawing_without_an_active_programme_does_not_error(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    """The programme is still 'draft' — nothing to end, and capture_consent
    must not raise just because there was no active programme to cascade to."""
    pid = registered_patient.patient.id
    capture_consent(
        db_session, _grant(pid, ConsentPurpose.VOICE_CONTACT), actor_user_id=actor_user_id
    )

    capture_consent(
        db_session, _withdraw(pid, ConsentPurpose.VOICE_CONTACT), actor_user_id=actor_user_id
    )

    programme = db_session.get(CareProgramme, registered_patient.programme.id)
    assert programme is not None
    assert programme.status is ProgrammeStatus.DRAFT
