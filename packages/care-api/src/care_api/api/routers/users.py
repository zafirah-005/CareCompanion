from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from care_api.api.deps import get_session
from care_api.schemas.users import UserRead
from care_api.services.users import list_users

router = APIRouter(tags=["users"])


@router.get("/users", response_model=list[UserRead])
def get_users(
    facility_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
) -> list[UserRead]:
    """Feeds the dashboard's "acting as" picker.

    Dev-only stopgap, not real auth — deliberately NOT behind
    ``get_actor_context``: this is the bootstrap case that dependency can't
    serve (there's no acting identity yet to resolve), same reasoning as
    ``POST /facilities``. ``users`` carries no RLS (migration 0005), so
    there's no chicken-and-egg problem in querying it directly.
    """
    return list_users(session, facility_id=facility_id)
