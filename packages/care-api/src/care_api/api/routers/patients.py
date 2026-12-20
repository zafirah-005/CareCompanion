from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from care_api.api.deps import ActorContext, get_actor_context, get_session
from care_api.db.enums import LanguageCode
from care_api.schemas.common import InputModel
from care_api.schemas.onboarding import (
    PatientOnboardingCreate,
    PatientOnboardingResult,
    PatientRead,
)
from care_api.services.patients import register_patient, update_preferred_language

router = APIRouter(tags=["patients"])


class PatientLanguageUpdate(InputModel):
    language: LanguageCode


@router.post(
    "/patients", response_model=PatientOnboardingResult, status_code=status.HTTP_201_CREATED
)
def create_patient(
    payload: PatientOnboardingCreate,
    session: Annotated[Session, Depends(get_session)],
    # DB-05: real actor identity, not the bare header — register_patient checks
    # payload.facility_id against actor.facility_id (ForbiddenError otherwise),
    # and this is also what sets the RLS session context patients/its
    # descendants now require on every read and write.
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> PatientOnboardingResult:
    """ON-01: register a patient and create their draft programme in one step."""
    return register_patient(
        session, payload, actor_user_id=actor.user_id, actor_facility_id=actor.facility_id
    )


@router.patch("/patients/{patient_id}/preferred-language", response_model=PatientRead)
def update_patient_preferred_language(
    patient_id: uuid.UUID,
    payload: PatientLanguageUpdate,
    session: Annotated[Session, Depends(get_session)],
    # DB-05: get_actor_context, like every other route — update_preferred_language
    # does session.get(Patient, ...), which is RLS-scoped and needs
    # app.current_facility_id set or it 404s even for a real patient. This is
    # unrelated to the actor_kind="patient" audit labeling below: voice-runner
    # calls this in-process via services.patients directly (its own Session,
    # never through HTTP/FastAPI at all), so there is no real "impersonation"
    # scenario here to protect against — the header is always a real
    # care-team/system user id, same as every other route.
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> PatientRead:
    """CV-12: persist a mid-call language switch as the patient's new default.

    Uses ``get_actor_context`` for the same RLS reason as every other route.
    The audit trail still records ``actor_kind="patient"`` (see
    ``services.patients.update_preferred_language``) because the header,
    even though it always names a real care-team/system user, represents the
    patient's own spoken instruction being relayed — not a staff decision.
    """
    return update_preferred_language(
        session,
        patient_id,
        language=payload.language,
        actor_kind="patient",
        actor_id=actor.user_id,
    )
