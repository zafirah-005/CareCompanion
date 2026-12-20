"""ON-04, PL-04: per-purpose consent capture.

``consents`` holds exactly one row per (patient, purpose) — CURRENT state,
updated in place as it transitions (grant -> withdraw -> re-grant, ...). The
historical trail of who changed what, when, from what to what lives in
audit_log (GV-04: before/after on every change), which is the append-only
record — not this table. See db/schema.sql for the reasoning.
"""

from __future__ import annotations

import datetime
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import ConsentPurpose, ConsentState, ProgrammeStatus
from care_api.db.models import CareProgramme, Consent, Patient
from care_api.schemas.consent import ConsentCreate, ConsentRead
from care_api.services.audit import record_audit_event
from care_api.services.errors import ConsentAlreadyGrantedError, NotFoundError
from care_api.services.lifecycle import withdraw_programme
from care_api.services.patient_notifications import confirm_consent_withdrawal
from care_api.services.retention import (
    apply_withdrawal_retention,
    default_retention_days_by_purpose,
)

#: 4.3: a call cannot be placed at all without both — see
#: activation._ALWAYS_REQUIRED_PURPOSES and scheduler.gating.check_gate.
#: Withdrawing either one while a programme is active ends the programme,
#: not just the next call.
_PURPOSES_THAT_END_A_PROGRAMME = frozenset(
    {ConsentPurpose.VOICE_CONTACT, ConsentPurpose.DATA_PROCESSING}
)


def capture_consent(
    session: Session,
    payload: ConsentCreate,
    *,
    actor_user_id: uuid.UUID,
) -> ConsentRead:
    if session.get(Patient, payload.patient_id) is None:
        raise NotFoundError(f"patient {payload.patient_id} not found")

    existing = session.execute(
        select(Consent).where(
            Consent.patient_id == payload.patient_id, Consent.purpose == payload.purpose
        )
    ).scalar_one_or_none()

    already_granted = existing is not None and existing.state is ConsentState.GRANTED
    if already_granted and payload.state is ConsentState.GRANTED:
        raise ConsentAlreadyGrantedError(
            f"{payload.purpose.value} is already granted for this patient"
        )

    before = ConsentRead.model_validate(existing).model_dump(mode="json") if existing else None
    consent = existing or Consent(patient_id=payload.patient_id, purpose=payload.purpose)
    consent.state = payload.state
    consent.notice_version = payload.notice_version
    consent.notice_language = payload.notice_language
    consent.granted_at = payload.granted_at
    consent.withdrawn_at = payload.withdrawn_at
    consent.captured_by_user_id = payload.captured_by_user_id
    if existing is None:
        session.add(consent)
    session.flush()

    consent_read = ConsentRead.model_validate(consent)
    record_audit_event(
        session,
        actor_kind="user",
        actor_id=actor_user_id,
        patient_id=consent.patient_id,
        event_type=f"consent.{payload.state.value}",
        subject_table="consents",
        subject_id=consent.id,
        before=before,
        after=consent_read.model_dump(mode="json"),
    )

    if payload.state is ConsentState.WITHDRAWN:
        _apply_withdrawal_effects(session, consent=consent, actor_user_id=actor_user_id)

    return consent_read


def _apply_withdrawal_effects(
    session: Session, *, consent: Consent, actor_user_id: uuid.UUID
) -> None:
    """4.3: everything a withdrawal triggers beyond the consent row itself —
    confirm to the patient, apply retention, and (for the two always-required
    purposes) end any active programme so the block is visible, not just an
    invisible runtime gate."""
    now = datetime.datetime.now(datetime.UTC)

    confirm_consent_withdrawal(
        session, patient_id=consent.patient_id, purpose=consent.purpose, now=now
    )
    apply_withdrawal_retention(
        session,
        patient_id=consent.patient_id,
        consent_id=consent.id,
        purpose=consent.purpose,
        now=now,
        retention_days_by_purpose=default_retention_days_by_purpose(),
    )

    if consent.purpose in _PURPOSES_THAT_END_A_PROGRAMME:
        active_programme_id = session.execute(
            select(CareProgramme.id).where(
                CareProgramme.patient_id == consent.patient_id,
                CareProgramme.status == ProgrammeStatus.ACTIVE,
            )
        ).scalar_one_or_none()
        if active_programme_id is not None:
            withdraw_programme(session, active_programme_id, actor_user_id=actor_user_id)
