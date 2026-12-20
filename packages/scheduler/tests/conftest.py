"""Shared fixtures for scheduler's DB-backed activity tests.

Scheduler has no schema or migrations of its own — it reads/writes care-api's
tables (``patients``, ``care_programmes``, ``consents``, ``call_attempts``,
...) — so this mirrors ``care_api``'s and ``notifier``'s own
``tests/conftest.py`` almost exactly, pointed at care-api's migrations
directory. Skipped when no database is reachable, same contract as those
suites.

DB-05: scheduler's real worker (``scheduler.worker.run_worker``) connects as
``care_system`` (``DATABASE_URL_SYSTEM``), not ``care_app`` — it sweeps every
active patient across every facility with no single "acting user" to scope an
RLS session to (see ``worker.py``'s module docstring). These fixtures connect
the same way, both to match production and because several fixtures here
``commit()`` mid-test (``facility_id``, ``registered_patient``,
``active_programme``) — a `care_app` session's `set_config(..., is_local=true)`
would reset on each commit, so a facility-scoped RLS workaround wouldn't even
hold for the whole test; `care_system`'s BYPASSRLS sidesteps that entirely.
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
from sqlalchemy.orm import Session, sessionmaker

from care_api.db import make_engine, make_session_factory
from care_api.db.enums import ConsentPurpose, ConsentState, ProgrammeStatus
from care_api.db.models import CareProgramme, Consent, Facility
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
def session_factory(migrated_db: str, system_url: str) -> Iterator[sessionmaker[Session]]:
    engine = make_engine(system_url)
    try:
        yield make_session_factory(engine)
    finally:
        engine.dispose()


@pytest.fixture
def db_session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def facility_id(db_session: Session) -> uuid.UUID:
    facility = Facility(name="Test Clinic")
    db_session.add(facility)
    db_session.flush()
    db_session.commit()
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
    result = register_patient(
        db_session, payload, actor_user_id=uuid.uuid4(), actor_facility_id=facility_id
    )
    db_session.commit()
    return result


_CALL_CONFIG = {
    "timezone": "Asia/Kolkata",
    "call_window": {"start": "08:00", "end": "20:00"},
    "check_in_times": ["09:00"],
    "dnd_windows": [{"start": "13:00", "end": "14:00"}],
    "retry": {"max_attempts": 3, "retry_delay_minutes": 30},
}


@pytest.fixture
def active_programme(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> CareProgramme:
    programme = db_session.get(CareProgramme, registered_patient.programme.id)
    assert programme is not None
    programme.status = ProgrammeStatus.ACTIVE
    programme.call_config = dict(_CALL_CONFIG)
    db_session.add(
        Consent(
            patient_id=registered_patient.patient.id,
            purpose=ConsentPurpose.VOICE_CONTACT,
            state=ConsentState.GRANTED,
            notice_version="dpdp-v1",
            notice_language="mr",
        )
    )
    db_session.flush()
    db_session.commit()
    return programme
