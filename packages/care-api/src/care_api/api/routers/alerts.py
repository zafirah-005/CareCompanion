"""Phase 4 §2: the alerts API — acknowledge / close / action, exposing the
lifecycle that already existed in ``services/alerts.py`` for the scheduler
and voice-runner's hot path, plus the new "actioned" step for the dashboard.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from care_api.api.deps import ActorContext, get_actor_context, get_session
from care_api.schemas.dashboard import AlertWithReasonRead
from care_api.schemas.events import AlertActionCreate, AlertCloseCreate, AlertRead
from care_api.services.alerts import acknowledge_alert, close_alert, record_alert_action
from care_api.services.dashboard import list_patient_alerts

router = APIRouter(tags=["alerts"])


@router.get("/patients/{patient_id}/alerts", response_model=list[AlertWithReasonRead])
def get_patient_alerts(
    patient_id: uuid.UUID,
    actor: Annotated[ActorContext, Depends(get_actor_context)],
    session: Annotated[Session, Depends(get_session)],
) -> list[AlertWithReasonRead]:
    """This patient's alerts, newest first, each with the rule that fired and
    why in plain words (the dashboard refreshes this while the page is open)."""
    del actor  # required only so get_actor_context sets the RLS facility scope
    return list_patient_alerts(session, patient_id)


@router.post("/alerts/{alert_id}/acknowledge", response_model=AlertRead)
def post_acknowledge_alert(
    alert_id: uuid.UUID,
    actor: Annotated[ActorContext, Depends(get_actor_context)],
    session: Annotated[Session, Depends(get_session)],
) -> AlertRead:
    now = datetime.datetime.now(datetime.UTC)
    return acknowledge_alert(session, alert_id=alert_id, now=now, actor_user_id=actor.user_id)


@router.post("/alerts/{alert_id}/close", response_model=AlertRead)
def post_close_alert(
    alert_id: uuid.UUID,
    payload: AlertCloseCreate,
    actor: Annotated[ActorContext, Depends(get_actor_context)],
    session: Annotated[Session, Depends(get_session)],
) -> AlertRead:
    now = datetime.datetime.now(datetime.UTC)
    return close_alert(
        session,
        alert_id=alert_id,
        closed_by_user_id=actor.user_id,
        now=now,
        note=payload.note,
    )


@router.post("/alerts/{alert_id}/actions", response_model=AlertRead)
def post_alert_action(
    alert_id: uuid.UUID,
    payload: AlertActionCreate,
    actor: Annotated[ActorContext, Depends(get_actor_context)],
    session: Annotated[Session, Depends(get_session)],
) -> AlertRead:
    now = datetime.datetime.now(datetime.UTC)
    return record_alert_action(
        session,
        alert_id=alert_id,
        actor_user_id=actor.user_id,
        action=payload.action,
        note=payload.note,
        now=now,
    )
