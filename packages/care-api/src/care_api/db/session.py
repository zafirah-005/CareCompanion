"""Engine and session factories.

Plain synchronous SQLAlchemy 2.0. Nothing here opens a connection at import time;
:func:`make_engine` is lazy and :func:`make_session_factory` only binds a factory.
"""

from __future__ import annotations

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


def make_engine(url: str, *, echo: bool = False) -> Engine:
    """Build a synchronous engine for ``url`` (expects the ``postgresql+psycopg`` driver)."""
    return create_engine(url, echo=echo, pool_pre_ping=True, future=True)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    """A ``sessionmaker`` bound to ``engine``; ``expire_on_commit`` off for read-after-write."""
    return sessionmaker(bind=engine, expire_on_commit=False, class_=Session)
