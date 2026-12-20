from __future__ import annotations

import datetime
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from care_api.api.deps import ActorContext, get_actor_context, get_session
from care_api.schemas.call_schedule import CallScheduleRead, CallScheduleUpdate
from care_api.services.call_schedule import (
    get_call_schedule,
    request_call_soon,
    set_call_schedule,
)

router = APIRouter(tags=["call-schedule"])


@router.get("/patients/{patient_id}/call-schedule", response_model=CallScheduleRead)
def read_call_schedule(
    patient_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> CallScheduleRead:
    """When this patient is scheduled to be called (off by default)."""
    del actor  # required only so get_actor_context sets the RLS facility scope
    return get_call_schedule(session, patient_id, now=datetime.datetime.now(datetime.UTC))


@router.put("/patients/{patient_id}/call-schedule", response_model=CallScheduleRead)
def update_call_schedule(
    patient_id: uuid.UUID,
    payload: CallScheduleUpdate,
    session: Annotated[Session, Depends(get_session)],
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> CallScheduleRead:
    """Turn the daily call on or off and set its time (India local time)."""
    return set_call_schedule(
        session,
        patient_id,
        payload,
        actor_user_id=actor.user_id,
        now=datetime.datetime.now(datetime.UTC),
    )


@router.post("/patients/{patient_id}/call-schedule/call-soon", response_model=CallScheduleRead)
def call_soon(
    patient_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> CallScheduleRead:
    """Demo: ask the scheduler to call this patient in about a minute, once."""
    return request_call_soon(
        session,
        patient_id,
        actor_user_id=actor.user_id,
        now=datetime.datetime.now(datetime.UTC),
    )
