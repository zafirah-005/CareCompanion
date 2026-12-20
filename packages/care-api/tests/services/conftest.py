"""Fixtures shared by the service-layer tests.

``audit_log.actor_id`` has no foreign key (an audit row must never be blocked by
referential integrity), so a bare random UUID is fine there. But several other
*_user_id columns DO carry a real FK to ``users`` (e.g.
``rule_versions.authored_by_user_id``) — ``actor_user_id`` therefore backs onto
a real seeded ``User`` row, not just a random UUID, so tests that flow into one
of those columns don't hit a FK violation.
"""

from __future__ import annotations

import datetime
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from care_api.db.models import Facility, User
from care_api.schemas.onboarding import PatientOnboardingCreate, PatientOnboardingResult
from care_api.services.patients import register_patient


@pytest.fixture
def actor_user_id(db_session: Session, facility_id: uuid.UUID) -> uuid.UUID:
    user = User(facility_id=facility_id, full_name="Test Actor", role="clinician")
    db_session.add(user)
    db_session.flush()
    return user.id


@pytest.fixture
def facility_id(db_session: Session) -> uuid.UUID:
    facility = Facility(name="Test Clinic")
    db_session.add(facility)
    db_session.flush()
    # DB-05: row-level security (migration 0005) hides every patient-scoped
    # row from `db_session` (it connects as care_app, not the table owner)
    # until `app.current_facility_id` is set. Production sets this via
    # `get_actor_context` per request; these tests call service functions
    # directly, bypassing the API layer entirely, so this fixture is the
    # stand-in. `db_session` never commits mid-test (see its docstring), so
    # this `is_local` setting — SET LOCAL's parameterizable equivalent —
    # holds for this whole test's single transaction.
    db_session.execute(
        text("SELECT set_config('app.current_facility_id', :fid, true)"),
        {"fid": str(facility.id)},
    )
    return facility.id


@pytest.fixture
def registered_patient(
    db_session: Session, facility_id: uuid.UUID, actor_user_id: uuid.UUID
) -> PatientOnboardingResult:
    """A patient with a draft programme, via the service under test in test_patients.py
    (dogfooding it here is deliberate: every other service test also re-proves it works)."""
    payload = PatientOnboardingCreate(
        facility_id=facility_id,
        full_name="Asha Patil",
        phone_e164="+919812345678",
        preferred_language="mr",
        starts_on=datetime.date(2026, 9, 1),
        ends_on=datetime.date(2026, 10, 1),
    )
    return register_patient(
        db_session, payload, actor_user_id=actor_user_id, actor_facility_id=facility_id
    )
