"""Declarative base and the shared metadata naming convention.

The naming convention makes constraint and index names deterministic, so future
``alembic revision --autogenerate`` runs produce clean, reviewable diffs.
"""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# Alembic's recommended convention (docs: "The Importance of Naming Constraints").
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Base class for every ORM model in care-api."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
