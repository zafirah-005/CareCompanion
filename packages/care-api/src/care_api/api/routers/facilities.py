from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from care_api.api.deps import get_actor_user_id, get_session
from care_api.schemas.onboarding import FacilityCreate, FacilityRead
from care_api.services.facilities import create_facility, list_facilities

router = APIRouter(tags=["facilities"])

_Session = Annotated[Session, Depends(get_session)]


@router.post("/facilities", response_model=FacilityRead, status_code=status.HTTP_201_CREATED)
def create_facility_endpoint(
    payload: FacilityCreate,
    session: _Session,
    # Deliberately NOT get_actor_context: `facilities` carries no RLS (see
    # migration 0005's docstring — a facility must exist before any user or
    # patient can), and this IS the bootstrap case get_actor_context can't
    # serve — there may be no `users` row yet for the facility being created.
    actor_user_id: Annotated[uuid.UUID, Depends(get_actor_user_id)],
) -> FacilityRead:
    """Register a new facility to onboard patients under."""
    return create_facility(session, payload, actor_user_id=actor_user_id)


@router.get("/facilities", response_model=list[FacilityRead])
def list_facilities_endpoint(session: _Session) -> list[FacilityRead]:
    """Every facility, for the onboarding UI's facility picker. Read-only, no auth needed."""
    return list_facilities(session)
