"""Shared fixtures.

voice-runner owns no tables or migration of its own — it writes to
``call_attempts``/``call_turns``/``patients``/etc., which belong to care-api's
schema (``packages/care-api/src/care_api/db/migrations``). DB-backed tests here
reuse *that* migration, same pattern as care-api's own conftest.py.

When no database is reachable every DB fixture calls ``pytest.skip`` so the
non-DB suite still runs locally. CI provides a ``postgres:16`` service.

DB-05: voice-runner's real CLI (``voice_runner.cli._run``) connects as
``care_system`` (``database_url_system``), not ``care_app`` — it places/records
calls for whichever patient it's currently handling, not scoped to one
facility, and (like scheduler) has no single "acting user" to build a
facility-scoped RLS session around. These fixtures do the same, both to match
production and because ``seeded_call`` below commits mid-fixture — a `care_app`
session's `set_config(..., is_local=true)` resets on commit, so a
facility-scoped workaround wouldn't hold anyway; `care_system`'s BYPASSRLS
sidesteps that entirely.
"""

from __future__ import annotations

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
from care_api.db.enums import LanguageCode
from care_api.db.models import CareProgramme, Facility, Patient
from content_service.seed.run import seed_all
from voice_runner.persistence import open_call_attempt

# tests/conftest.py -> voice-runner/ -> packages/ ; then across to care-api/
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
def system_url(owner_url: str) -> str:
    del owner_url  # required only so this fixture resolves after the server-up check
    url = os.environ.get("DATABASE_URL_SYSTEM")
    if not url:
        pytest.skip("DATABASE_URL_SYSTEM not set")
    return url


@pytest.fixture(scope="session")
def alembic_cfg(owner_url: str) -> Config:
    del owner_url
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    return cfg


@pytest.fixture
def migrated_db(alembic_cfg: Config, owner_url: str) -> Iterator[str]:
    """A freshly migrated database; torn back down to base afterwards."""
    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")
    yield owner_url
    command.downgrade(alembic_cfg, "base")


@pytest.fixture
def db_session(migrated_db: str, system_url: str) -> Iterator[Session]:
    """An ORM Session connected as the cross-facility system role (care_system)."""
    del migrated_db
    engine = make_engine(system_url)
    session = make_session_factory(engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def seeded_call(db_session: Session, migrated_db: str) -> tuple[uuid.UUID, uuid.UUID]:
    """A committed call_attempt (call_turns' FK target) plus the patient id,
    with content-service's draft seed content loaded. Shared by every
    DialogueGraphProcessor test — test_dialogue.py and test_hot_rules.py."""
    del migrated_db
    seed_all(db_session)
    facility = Facility(name="Dialogue Test Clinic")
    db_session.add(facility)
    db_session.flush()
    patient = Patient(
        facility_id=facility.id,
        full_name="Dialogue Patient",
        phone_e164="+919000000010",
        preferred_language=LanguageCode.ENGLISH,
    )
    db_session.add(patient)
    db_session.flush()
    programme = CareProgramme(patient_id=patient.id, starts_on="2026-09-01", ends_on="2026-10-01")
    db_session.add(programme)
    db_session.commit()
    attempt = open_call_attempt(
        db_session, patient_id=patient.id, programme_id=programme.id, language=LanguageCode.ENGLISH
    )
    return attempt.id, patient.id
