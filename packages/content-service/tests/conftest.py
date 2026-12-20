"""Shared fixtures.

content-service owns no tables or migration of its own — it writes to
``content_items``/``content_versions``/``content_audio``, which belong to
care-api's schema (``packages/care-api/src/care_api/db/migrations``).
DB-backed tests here reuse *that* migration, same pattern as voice-runner's
own conftest.py.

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
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from care_api.db import make_engine, make_session_factory

# tests/conftest.py -> content-service/ -> packages/ ; then across to care-api/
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
def app_url(owner_url: str) -> str:
    del owner_url
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL not set")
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
def db_session(migrated_db: str, app_url: str) -> Iterator[Session]:
    """An ORM Session connected as the *application* role (care_app)."""
    del migrated_db
    engine = make_engine(app_url)
    session = make_session_factory(engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()
