"""Phase 4 §3: the care-team dashboard's read surface — patient list,
priority ranking, and the consolidated patient view. Zero logic here, per the
existing router convention (see routers/alerts.py, routers/rules.py): each
endpoint resolves ``now`` and calls exactly one service function.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from care_api.api.deps import ActorContext, get_actor_context, get_session
from care_api.schemas.dashboard import (
    DecliningPatientRead,
    PatientDetailRead,
    PatientSummaryRead,
    PriorityPatientRead,
    ProgressTrendRead,
)
from care_api.services.dashboard import (
    get_patient_detail,
    get_patient_progress,
    list_declining_patients,
    list_patient_summaries,
    list_priority_patients,
)

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard/patients", response_model=list[PatientSummaryRead])
def get_patient_summaries(
    session: Annotated[Session, Depends(get_session)],
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> list[PatientSummaryRead]:
    now = datetime.datetime.now(datetime.UTC)
    return list_patient_summaries(session, actor=actor, now=now)


@router.get("/dashboard/priority", response_model=list[PriorityPatientRead])
def get_priority_patients(
    session: Annotated[Session, Depends(get_session)],
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> list[PriorityPatientRead]:
    now = datetime.datetime.now(datetime.UTC)
    return list_priority_patients(session, actor=actor, now=now)


@router.get("/dashboard/patients/{patient_id}", response_model=PatientDetailRead)
def get_patient_detail_endpoint(
    patient_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> PatientDetailRead:
    now = datetime.datetime.now(datetime.UTC)
    return get_patient_detail(session, actor=actor, patient_id=patient_id, now=now)


@router.get("/dashboard/patients/{patient_id}/progress", response_model=ProgressTrendRead)
def get_patient_progress_endpoint(
    patient_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
    actor: Annotated[ActorContext, Depends(get_actor_context)],
    days: int = 30,
) -> ProgressTrendRead:
    """PR-01: the 7-day trend view and 30-day recovery journey."""
    now = datetime.datetime.now(datetime.UTC)
    return get_patient_progress(session, actor=actor, patient_id=patient_id, now=now, days=days)


@router.get("/dashboard/decline-review", response_model=list[DecliningPatientRead])
def get_decline_review(
    session: Annotated[Session, Depends(get_session)],
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> list[DecliningPatientRead]:
    """PR-01: active patients ordered by 7-day trend, most declining first —
    decline-pattern surfacing for clinical review."""
    now = datetime.datetime.now(datetime.UTC)
    return list_declining_patients(session, actor=actor, now=now)
