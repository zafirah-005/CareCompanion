from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from care_api.api.deps import ActorContext, get_actor_context, get_session
from care_api.config import get_settings
from care_api.schemas.calls import CallStatusRead, RecentCallRead
from care_api.services.calls import (
    CallDialer,
    HttpCallDialer,
    get_patient_call,
    list_patient_calls,
    request_patient_call,
)

router = APIRouter(tags=["calls"])


def get_call_dialer() -> CallDialer:
    return HttpCallDialer(get_settings().voice_runner_url)


@router.post(
    "/patients/{patient_id}/calls",
    response_model=CallStatusRead,
    status_code=status.HTTP_201_CREATED,
)
def start_call(
    patient_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
    actor: Annotated[ActorContext, Depends(get_actor_context)],
    dialer: Annotated[CallDialer, Depends(get_call_dialer)],
) -> CallStatusRead:
    """Start an outbound check-in call to this patient now (dev-only calling:
    voice-runner refuses any number that is not on its allowlist)."""
    return request_patient_call(session, patient_id, actor_user_id=actor.user_id, dialer=dialer)


@router.get("/patients/{patient_id}/calls", response_model=list[RecentCallRead])
def list_calls(
    patient_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> list[RecentCallRead]:
    """The patient's recent calls, newest first, with the answers saved from each."""
    del actor  # required only so get_actor_context sets the RLS facility scope
    return list_patient_calls(session, patient_id)


@router.get("/patients/{patient_id}/calls/{call_id}", response_model=CallStatusRead)
def read_call(
    patient_id: uuid.UUID,
    call_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> CallStatusRead:
    """How the call is going, and every answer saved from it so far."""
    del actor  # required only so get_actor_context sets the RLS facility scope
    return get_patient_call(session, patient_id, call_id)
