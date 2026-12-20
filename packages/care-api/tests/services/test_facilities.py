"""Facility registration and listing — enables the onboarding UI's facility picker."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.models import AuditLog
from care_api.schemas.onboarding import FacilityCreate
from care_api.services.facilities import create_facility, list_facilities


def test_create_facility_returns_the_new_facility(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    result = create_facility(
        db_session, FacilityCreate(name="Sunrise Clinic"), actor_user_id=actor_user_id
    )

    assert result.name == "Sunrise Clinic"
    assert result.id is not None


def test_create_facility_writes_an_audit_log_row_with_no_patient(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    result = create_facility(
        db_session, FacilityCreate(name="Sunrise Clinic"), actor_user_id=actor_user_id
    )

    event = db_session.execute(
        select(AuditLog).where(AuditLog.subject_id == result.id)
    ).scalar_one()
    assert event.event_type == "facility.created"
    assert event.subject_table == "facilities"
    assert event.patient_id is None
    assert event.actor_id == actor_user_id


def test_list_facilities_returns_every_facility_alphabetically(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    create_facility(db_session, FacilityCreate(name="Zenith Hospital"), actor_user_id=actor_user_id)
    create_facility(db_session, FacilityCreate(name="Amber Clinic"), actor_user_id=actor_user_id)

    names = [f.name for f in list_facilities(db_session)]

    assert names.index("Amber Clinic") < names.index("Zenith Hospital")


def test_list_facilities_on_an_empty_database_is_an_empty_list(db_session: Session) -> None:
    assert list_facilities(db_session) == []
