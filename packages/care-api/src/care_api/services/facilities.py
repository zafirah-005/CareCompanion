"""Facilities: the parent a patient is registered under.

Minimal by design — creation and listing only, no update/delete. Added so the
dashboard onboarding wizard has somewhere to attach a new patient; until now
facilities were assumed pre-provisioned directly in the database (see
tests/api/conftest.py's prior facility_id fixture).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.models import Facility
from care_api.schemas.onboarding import FacilityCreate, FacilityRead
from care_api.services.audit import record_audit_event


def create_facility(
    session: Session, payload: FacilityCreate, *, actor_user_id: uuid.UUID
) -> FacilityRead:
    facility = Facility(name=payload.name)
    session.add(facility)
    session.flush()
    read = FacilityRead.model_validate(facility)
    record_audit_event(
        session,
        actor_kind="user",
        actor_id=actor_user_id,
        patient_id=None,
        event_type="facility.created",
        subject_table="facilities",
        subject_id=facility.id,
        after=read.model_dump(mode="json"),
    )
    return read


def list_facilities(session: Session) -> list[FacilityRead]:
    facilities = session.execute(select(Facility).order_by(Facility.name)).scalars().all()
    return [FacilityRead.model_validate(facility) for facility in facilities]
