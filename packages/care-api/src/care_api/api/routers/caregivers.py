from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from care_api.api.deps import ActorContext, get_actor_context, get_session
from care_api.schemas.onboarding import CaregiverCreate, CaregiverRead
from care_api.services.caregivers import register_caregiver

router = APIRouter(tags=["caregivers"])


@router.post("/caregivers", response_model=CaregiverRead, status_code=status.HTTP_201_CREATED)
def create_caregiver(
    payload: CaregiverCreate,
    session: Annotated[Session, Depends(get_session)],
    # DB-05: caregivers is patient_id-scoped RLS — get_actor_context is what
    # sets the session's facility context an unknown/cross-facility patient_id
    # now relies on to 404 correctly (see services.caregivers.register_caregiver).
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> CaregiverRead:
    """ON-03: caregiver register — relationship and patient authorisation."""
    return register_caregiver(session, payload, actor_user_id=actor.user_id)
