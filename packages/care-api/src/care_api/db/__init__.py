"""care-api database layer: SQLAlchemy 2.0 models, enums, engine/session factories.

The Alembic migrations under ``migrations/`` are the source of truth for the live
schema. ``models.py`` mirrors ``db/schema.sql`` and must stay in lock-step with the
first migration (a test asserts this).

Importing this package imports ``models`` as a side effect, so ``Base.metadata`` is
fully populated for Alembic's ``target_metadata`` and for tests.
"""

from care_api.db import models
from care_api.db.base import Base
from care_api.db.session import make_engine, make_session_factory

__all__ = ["Base", "make_engine", "make_session_factory", "models"]
