"""Shared fixtures.

DB-backed tests need a reachable PostgreSQL and these connection URLs:

* ``DATABASE_URL_MIGRATIONS`` — owner role, used to run the migration.
* ``DATABASE_URL``            — application role (``care_app``), used to prove the
  append-only grant on ``audit_log`` and RLS's facility scoping.
* ``DATABASE_URL_SYSTEM``     — cross-facility role (``care_system``, BYPASSRLS),
  used only by the RLS test that proves it actually bypasses (falls back to
  ``DATABASE_URL_MIGRATIONS``'s host and swaps in the ``care_system`` role's
  own credentials when unset — see ``system_url`` below).

When no database is reachable every DB fixture calls ``pytest.skip`` so the
non-DB suite still runs locally. CI provides a ``postgres:16`` service.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from care_api.db import make_engine, make_session_factory

CARE_API_DIR = Path(__file__).resolve().parents[1]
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
def app_url(owner_url: str) -> str:
    # owner_url already proved the server is up. The care_app role is created by
    # the migration, so don't probe it here (session fixtures resolve before the
    # function-scoped migrated_db that builds it).
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL not set")
    return url


@pytest.fixture(scope="session")
def system_url(owner_url: str) -> str:
    """The cross-facility role (``care_system``, BYPASSRLS) — see config.py's
    ``database_url_system``. Same "don't probe yet" reasoning as ``app_url``:
    the role is created by migration 0005, not yet at session-fixture time."""
    del owner_url  # only ordering: prove the server is up before we care about this role
    url = os.environ.get("DATABASE_URL_SYSTEM")
    if not url:
        pytest.skip("DATABASE_URL_SYSTEM not set")
    return url


@pytest.fixture(scope="session")
def alembic_cfg(owner_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    return cfg


APP_ROLE = "care_app"
SYSTEM_ROLE = "care_system"  # DB-05: cross-facility, BYPASSRLS — see migration 0005


def _reset_to_clean_slate(owner_url: str) -> None:
    """Drop everything in `public`, including `care_app`/`care_system`, rather
    than trusting `alembic downgrade(base)` to have fully undone it.

    Downgrade only reverses what each migration's own `downgrade()` knows how to
    reverse. Either role's grants can drift out of sync with that history — e.g.
    a role left over from a schema that predates the current migrations after a
    `make db-reset` mid-development — so relying on downgrade alone can start a
    test against a role with permissions no current migration would have
    granted it. Tests must set this up themselves rather than assume a prior
    `make up`/`make migrate` left a role in the shape they expect.
    """
    engine = create_engine(owner_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE"))
            conn.execute(text("CREATE SCHEMA public"))
            conn.execute(text(f"DROP ROLE IF EXISTS {APP_ROLE}"))
            conn.execute(text(f"DROP ROLE IF EXISTS {SYSTEM_ROLE}"))
    finally:
        engine.dispose()


@pytest.fixture
def migrated_db(alembic_cfg: Config, owner_url: str) -> Iterator[str]:
    """A freshly migrated database; torn back down to a clean slate afterwards."""
    _reset_to_clean_slate(owner_url)
    command.upgrade(alembic_cfg, "head")
    yield owner_url
    _reset_to_clean_slate(owner_url)


@pytest.fixture
def db_session(migrated_db: str, app_url: str) -> Iterator[Session]:
    """An ORM Session connected as the *application* role (care_app), against a
    freshly migrated database. Service functions flush but don't commit, so
    everything a test does is visible within this same session without one.
    """
    engine = make_engine(app_url)
    session = make_session_factory(engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def system_db_session(migrated_db: str, system_url: str) -> Iterator[Session]:
    """An ORM Session connected as the *cross-facility system* role
    (``care_system``, BYPASSRLS) — see ``config.py``'s ``database_url_system``
    and migration 0005. Used to prove scheduler/voice-runner's connection
    isn't blinded by RLS the way ``care_app``'s is."""
    engine = make_engine(system_url)
    session = make_session_factory(engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def seed_patient(migrated_db: str) -> str:
    """Insert one facility + patient (owner role); return the patient id."""
    engine = create_engine(migrated_db)
    with engine.begin() as conn:
        fid = conn.execute(
            text("INSERT INTO facilities (name) VALUES ('Test Clinic') RETURNING id")
        ).scalar_one()
        pid = conn.execute(
            text(
                "INSERT INTO patients (facility_id, full_name, phone_e164, preferred_language) "
                "VALUES (:f, 'Test Patient', '+919000000000', 'mr') RETURNING id"
            ),
            {"f": fid},
        ).scalar_one()
    engine.dispose()
    return str(pid)
