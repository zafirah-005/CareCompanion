from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from care_api.api.deps import ActorContext, get_actor_context, get_session
from care_api.schemas.care_plan import CareProgrammeRead
from care_api.services.activation import (
    ActivationReadiness,
    activate_programme,
    check_activation_readiness,
)
from care_api.services.lifecycle import complete_programme

router = APIRouter(tags=["activation"])


@router.get("/programmes/{programme_id}/activation-readiness", response_model=ActivationReadiness)
def get_activation_readiness(
    programme_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
    # DB-05: this reads CareProgramme/Patient, both RLS-scoped — despite being
    # "read-only, no auth needed" for authorization purposes, it still needs
    # get_actor_context to set the session's facility context, or RLS hides
    # every row and this always reports "not found" for a real programme.
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> ActivationReadiness:
    """ON-06: what, if anything, is blocking this programme from activating.

    Doesn't change any state, but the actor identity is still required — see
    the comment above.
    """
    return check_activation_readiness(session, programme_id)


@router.post("/programmes/{programme_id}/activate", response_model=CareProgrammeRead)
def activate(
    programme_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> CareProgrammeRead:
    """ON-06: activate — blocked unless check_activation_readiness says ready."""
    return activate_programme(session, programme_id, actor_user_id=actor.user_id)


@router.post("/programmes/{programme_id}/complete", response_model=CareProgrammeRead)
def complete(
    programme_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> CareProgrammeRead:
    """4.3: a care-team instruction to complete an active programme now,
    stopping all scheduled interactions and delivering the closing message.
    The end-date sweep (scheduler) reaches the same state through
    ``services.lifecycle.complete_programme`` directly, not this endpoint."""
    return complete_programme(session, programme_id, actor_user_id=actor.user_id)
