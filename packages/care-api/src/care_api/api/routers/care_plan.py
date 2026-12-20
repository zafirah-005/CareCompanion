from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from care_api.api.deps import ActorContext, get_actor_context, get_session
from care_api.schemas.care_plan import (
    AppointmentCreate,
    AppointmentRead,
    CareActivityCreate,
    CareActivityRead,
    CareProgrammeRead,
    MedicationCreate,
    MedicationRead,
    MedicationScheduleCreate,
    MedicationScheduleRead,
    VitalsConfigCreate,
    VitalsConfigRead,
)
from care_api.schemas.common import InputModel
from care_api.services.care_plan import (
    add_appointment,
    add_care_activity,
    add_medication,
    add_medication_schedule,
    add_vitals_config,
    set_activated_components,
)
from care_api.services.progress import set_progress_weights

router = APIRouter(tags=["care-plan"])

_Session = Annotated[Session, Depends(get_session)]
# DB-05: every route here reaches `patients` through a programme/medication_id
# — RLS (migration 0005) hides those rows entirely unless get_actor_context has
# set the session's facility context first. The bare get_actor_user_id no
# longer belongs on any of these.
_Actor = Annotated[ActorContext, Depends(get_actor_context)]


@router.post("/medications", response_model=MedicationRead, status_code=status.HTTP_201_CREATED)
def create_medication(
    payload: MedicationCreate, session: _Session, actor: _Actor
) -> MedicationRead:
    """ON-02: medications."""
    return add_medication(session, payload, actor_user_id=actor.user_id)


@router.post(
    "/medications/{medication_id}/schedules",
    response_model=MedicationScheduleRead,
    status_code=status.HTTP_201_CREATED,
)
def create_medication_schedule(
    medication_id: uuid.UUID,
    payload: MedicationScheduleCreate,
    session: _Session,
    actor: _Actor,
) -> MedicationScheduleRead:
    """MD-09: effective-dated dose schedule for an existing medication."""
    return add_medication_schedule(session, medication_id, payload, actor_user_id=actor.user_id)


@router.post(
    "/care-activities", response_model=CareActivityRead, status_code=status.HTTP_201_CREATED
)
def create_care_activity(
    payload: CareActivityCreate, session: _Session, actor: _Actor
) -> CareActivityRead:
    """ON-02: diet (kind='meal'), hydration, activity, physiotherapy."""
    return add_care_activity(session, payload, actor_user_id=actor.user_id)


@router.post("/vitals-config", response_model=VitalsConfigRead, status_code=status.HTTP_201_CREATED)
def create_vitals_config(
    payload: VitalsConfigCreate, session: _Session, actor: _Actor
) -> VitalsConfigRead:
    """ON-02: vitals to monitor, with clinician-set plausible bounds (VT-03)."""
    return add_vitals_config(session, payload, actor_user_id=actor.user_id)


@router.post("/appointments", response_model=AppointmentRead, status_code=status.HTTP_201_CREATED)
def create_appointment(
    payload: AppointmentCreate, session: _Session, actor: _Actor
) -> AppointmentRead:
    """ON-02: appointments."""
    return add_appointment(session, payload, actor_user_id=actor.user_id)


class SetActivatedComponentsRequest(InputModel):
    components: list[str]


@router.put(
    "/programmes/{programme_id}/activated-components",
    response_model=CareProgrammeRead,
)
def put_activated_components(
    programme_id: uuid.UUID,
    payload: SetActivatedComponentsRequest,
    session: _Session,
    actor: _Actor,
) -> CareProgrammeRead:
    """Which captured components actually appear in the call graph (ON-02, ON-06)."""
    return set_activated_components(
        session, programme_id, payload.components, actor_user_id=actor.user_id
    )


class SetProgressWeightsRequest(InputModel):
    weights: dict[str, float]


@router.put(
    "/programmes/{programme_id}/progress-weights",
    response_model=CareProgrammeRead,
)
def put_progress_weights(
    programme_id: uuid.UUID,
    payload: SetProgressWeightsRequest,
    session: _Session,
    actor: _Actor,
) -> CareProgrammeRead:
    """PR-01: the weights the nightly Care Progress materialisation uses for
    this programme."""
    programme = set_progress_weights(
        session, programme_id, payload.weights, actor_user_id=actor.user_id
    )
    return CareProgrammeRead.model_validate(programme)
