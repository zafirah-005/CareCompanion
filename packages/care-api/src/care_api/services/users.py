"""Phase 4 §3: lists the users a facility has, for the dashboard's "acting
as" picker. ``users`` carries no RLS (migration 0005 deliberately leaves it
open — see that migration's docstring), so this filters by the caller-given
``facility_id`` directly rather than relying on session-level scoping.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.models import User
from care_api.schemas.users import UserRead


def list_users(session: Session, *, facility_id: uuid.UUID) -> list[UserRead]:
    """Active users of one facility only — matches ``get_actor_context``'s own
    ``is_active`` check, so nobody is offered as an "acting as" choice who
    couldn't actually act."""
    users = (
        session.execute(
            select(User).where(User.facility_id == facility_id, User.is_active.is_(True))
        )
        .scalars()
        .all()
    )
    return [UserRead.model_validate(u) for u in users]
