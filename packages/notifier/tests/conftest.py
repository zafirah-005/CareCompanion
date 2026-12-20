"""Shared fixtures for notifier's DB-backed tests.

Notifier has no schema or migrations of its own — it reads/writes care-api's
tables (``patients``, ``caregivers``, ``consents``, ``alerts``, ...) — so this
mirrors ``care_api``'s own ``tests/conftest.py`` almost exactly, pointed at
care-api's migrations directory, plus a couple of fixtures (a registered
patient, a caregiver, a treating doctor) that notifier's tests actually need.
Skipped when no database is reachable, same contract as care-api's suite.

DB-05: notifier delivers/escalates alerts wherever they occur, not scoped to
one facility (like scheduler, no single "acting user" an RLS session could be
built around), so it connects as ``care_system`` (``DATABASE_URL_SYSTEM``,
BYPASSRLS) rather than ``care_app``. Notifier itself has no engine of its own
(it's a library — every function here just takes a ``Session``); whichever
process eventually holds that session in production is responsible for
connecting as ``care_system``, same as scheduler's worker does.
"""

from __future__ import annotations

import datetime
import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from care_api.db import make_engine, make_session_factory
from care_api.db.enums import ConsentPurpose, ConsentState
from care_api.db.models import Caregiver, Consent, Facility, Patient, User
from care_api.schemas.onboarding import PatientOnboardingCreate, PatientOnboardingResult
from care_api.services.patients import register_patient

CARE_API_DIR = Path(__file__).resolve().parents[2] / "care-api"
ALEMBIC_INI = CARE_API_DIR / "alembic.ini"
MIGRATIONS_DIR = CARE_API_DIR / "src" / "care_api" / "db" / "migrations"


def _reachable(url: str) -> bool:
    engine = create_engine(url)
    try:
        with engine.connect():
            return True
    except Exception:
        return False
    finally:
        engine.dispose()


@pytest.fixture(scope="session")
def owner_url() -> str:
    url = os.environ.get("DATABASE_URL_MIGRATIONS") or os.environ.get("DATABASE_URL")
    if not url or not _reachable(url):
        pytest.skip("no owner database reachable (set DATABASE_URL_MIGRATIONS)")
    return url


@pytest.fixture(scope="session")
def system_url() -> str:
    url = os.environ.get("DATABASE_URL_SYSTEM")
    if not url:
        pytest.skip("DATABASE_URL_SYSTEM not set")
    return url


@pytest.fixture(scope="session")
def alembic_cfg(owner_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    return cfg


@pytest.fixture
def migrated_db(alembic_cfg: Config, owner_url: str) -> Iterator[str]:
    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")
    yield owner_url
    command.downgrade(alembic_cfg, "base")


@pytest.fixture
def db_session(migrated_db: str, system_url: str) -> Iterator[Session]:
    engine = make_engine(system_url)
    session = make_session_factory(engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def facility_id(db_session: Session) -> uuid.UUID:
    facility = Facility(name="Test Clinic")
    db_session.add(facility)
    db_session.flush()
    return facility.id


@pytest.fixture
def registered_patient(db_session: Session, facility_id: uuid.UUID) -> PatientOnboardingResult:
    payload = PatientOnboardingCreate(
        facility_id=facility_id,
        full_name="Asha Patil",
        phone_e164="+919812345678",
        preferred_language="mr",
        starts_on=datetime.date(2026, 9, 1),
        ends_on=datetime.date(2026, 10, 1),
    )
    return register_patient(
        db_session, payload, actor_user_id=uuid.uuid4(), actor_facility_id=facility_id
    )


@pytest.fixture
def real_user_id(db_session: Session, facility_id: uuid.UUID) -> uuid.UUID:
    user = User(facility_id=facility_id, full_name="Dr. Iyer", role="nurse")
    db_session.add(user)
    db_session.flush()
    return user.id


@pytest.fixture
def treating_doctor_id(
    db_session: Session, facility_id: uuid.UUID, registered_patient: PatientOnboardingResult
) -> uuid.UUID:
    doctor = User(facility_id=facility_id, full_name="Dr. Rao", role="clinician")
    db_session.add(doctor)
    db_session.flush()
    patient = db_session.get(Patient, registered_patient.patient.id)
    assert patient is not None
    patient.treating_user_id = doctor.id
    db_session.flush()
    return doctor.id


@pytest.fixture
def consented_caregiver_id(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> uuid.UUID:
    """A caregiver authorised for 'alerts' with disclosure consent granted —
    the ordinary case notifier should be able to deliver to."""
    patient_id = registered_patient.patient.id
    db_session.add(
        Consent(
            patient_id=patient_id,
            purpose=ConsentPurpose.CAREGIVER_DISCLOSURE,
            state=ConsentState.GRANTED,
            notice_version="dpdp-v1",
            notice_language="mr",
        )
    )
    caregiver = Caregiver(
        patient_id=patient_id,
        full_name="Meena Patil",
        relationship="daughter",
        phone_e164="+919812345679",
        authorised_categories=["alerts"],
        is_primary=True,
    )
    db_session.add(caregiver)
    db_session.flush()
    return caregiver.id
