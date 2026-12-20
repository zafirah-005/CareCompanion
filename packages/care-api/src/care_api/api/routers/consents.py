from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from care_api.api.deps import ActorContext, get_actor_context, get_session
from care_api.schemas.consent import ConsentCreate, ConsentRead
from care_api.services.consent import capture_consent

router = APIRouter(tags=["consents"])


@router.post("/consents", response_model=ConsentRead, status_code=status.HTTP_201_CREATED)
def create_consent(
    payload: ConsentCreate,
    session: Annotated[Session, Depends(get_session)],
    # DB-05: consents is patient_id-scoped RLS — see caregivers.py's router
    # for why the bare get_actor_user_id is no longer enough here.
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> ConsentRead:
    """ON-04: capture a grant or a withdrawal for one purpose (payload.state picks which)."""
    return capture_consent(session, payload, actor_user_id=actor.user_id)
