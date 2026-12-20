"""ON-03: caregiver register.

Relationship and patient authorisation (GV-02: ``authorised_categories`` — what
this individual may receive, never assume "all") are already first-class on the
existing schema; this is a straightforward insert + audit.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from care_api.db.models import Caregiver, Patient
from care_api.schemas.onboarding import CaregiverCreate, CaregiverRead
from care_api.services.audit import record_audit_event
from care_api.services.errors import NotFoundError


def register_caregiver(
    session: Session,
    payload: CaregiverCreate,
    *,
    actor_user_id: uuid.UUID,
) -> CaregiverRead:
    if session.get(Patient, payload.patient_id) is None:
        raise NotFoundError(f"patient {payload.patient_id} not found")

    caregiver = Caregiver(
        patient_id=payload.patient_id,
        full_name=payload.full_name,
        relationship=payload.relationship,
        phone_e164=payload.phone_e164,
        preferred_language=payload.preferred_language,
        authorised_categories=payload.authorised_categories,
        is_primary=payload.is_primary,
    )
    session.add(caregiver)
    session.flush()

    caregiver_read = CaregiverRead.model_validate(caregiver)
    record_audit_event(
        session,
        actor_kind="user",
        actor_id=actor_user_id,
        patient_id=caregiver.patient_id,
        event_type="caregiver.registered",
        subject_table="caregivers",
        subject_id=caregiver.id,
        after=caregiver_read.model_dump(mode="json"),
    )
    return caregiver_read
