"""Request-scoped dependencies: the DB session and the (pre-auth) acting user."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from care_api.config import get_settings
from care_api.db import make_engine, make_session_factory
from care_api.db.models import User
from care_api.services.errors import NotFoundError


@lru_cache
def _engine() -> Engine:
    # Built once per process from the *application* URL (role: care_app).
    return make_engine(get_settings().database_url)


def reset_engine_cache_for_tests() -> None:
    """Test-only: dispose the cached engine so the next request re-authenticates.

    The test suite recreates the whole database — including dropping and
    recreating the ``care_app`` role itself — between tests (see
    tests/conftest.py's ``migrated_db``). A pooled connection opened under the
    old role can then behave inconsistently against the freshly recreated one
    (stale ACL state on an old session), which never happens in production,
    where the role is created once and never dropped.
    """
    if _engine.cache_info().currsize:
        _engine().dispose()
    _engine.cache_clear()


def get_session() -> Iterator[Session]:
    session = make_session_factory(_engine())()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_actor_user_id(
    x_acting_user_id: Annotated[uuid.UUID, Header(alias="X-Acting-User-Id")],
) -> uuid.UUID:
    """Who is performing this state change, for the audit trail.

    This is an explicit stand-in for real auth — there is no RBAC yet (that's a
    later phase per docs/architecture.md). It is NOT a security control: it does
    not verify the caller is who they claim, only records who they claim to be.
    """
    return x_acting_user_id


@dataclass(frozen=True)
class ActorContext:
    """The resolved, real identity behind ``X-Acting-User-Id`` (DB-05 / RBAC).

    Unlike ``get_actor_user_id`` above, a dependency returning this actually
    verifies the header against a live, active ``users`` row and establishes
    the Postgres session state row-level security relies on.
    """

    user_id: uuid.UUID
    role: str
    facility_id: uuid.UUID


def get_actor_context(
    session: Annotated[Session, Depends(get_session)],
    x_acting_user_id: Annotated[uuid.UUID, Header(alias="X-Acting-User-Id")],
) -> ActorContext:
    user = session.get(User, x_acting_user_id)
    if user is None or not user.is_active:
        # 404, not 401: "unknown" and "inactive" collapse to one observable
        # outcome ("this actor can't act") and stay inside the existing
        # ServiceError pipeline with no new wiring in api/errors.py.
        raise NotFoundError(f"user {x_acting_user_id} not found or inactive")

    # set_config(name, value, is_local=true) is the parameterizable equivalent
    # of `SET LOCAL` — plain SET/SET LOCAL don't accept bind parameters, and
    # string-formatting a UUID/role into raw SQL here would be its own
    # injection risk. get_session() never calls session.begin() explicitly, so
    # under SQLAlchemy 2.0's autobegin these execute() calls are what opens the
    # transaction; everything the request does afterward — until
    # get_session()'s own commit()/rollback() in its finally/except — runs
    # inside that same transaction, so the `is_local` (SET LOCAL-style)
    # scoping holds for the request's full duration. No change needed to
    # get_session() itself.
    for key, value in (
        ("app.current_user_id", str(user.id)),
        ("app.current_facility_id", str(user.facility_id)),
        ("app.current_role", user.role),
    ):
        session.execute(text("SELECT set_config(:k, :v, true)"), {"k": key, "v": value})

    return ActorContext(user.id, user.role, user.facility_id)
