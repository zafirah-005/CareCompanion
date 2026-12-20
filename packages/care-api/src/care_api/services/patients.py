"""ON-01: patient registration.

Demographics, contact, diagnosis, programme duration and preferred language are
captured together — one onboarding step creates the ``Patient`` row *and* a
draft ``CareProgramme`` row (duration lives on the programme, per db/schema.sql).
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from care_api.db.enums import LanguageCode
from care_api.db.models import CareProgramme, Facility, Patient
from care_api.schemas.care_plan import CareProgrammeRead
from care_api.schemas.onboarding import (
    PatientOnboardingCreate,
    PatientOnboardingResult,
    PatientRead,
)
from care_api.services.audit import record_audit_event
from care_api.services.errors import ForbiddenError, NotFoundError


def register_patient(
    session: Session,
    payload: PatientOnboardingCreate,
    *,
    actor_user_id: uuid.UUID,
    actor_facility_id: uuid.UUID,
) -> PatientOnboardingResult:
    # Validate the parent FK *before* inserting — otherwise an unknown
    # facility_id surfaces as a raw FK IntegrityError instead of a clean 404.
    if session.get(Facility, payload.facility_id) is None:
        raise NotFoundError(f"facility {payload.facility_id} not found")

    # DB-05: `payload.facility_id` is caller-supplied and could name a facility
    # other than the actor's own — RLS can't catch this one itself (it would
    # simply reject the INSERT's WITH CHECK, but only after `Facility` above
    # already proved the row exists, which would be a confusing 500). An actor
    # may only ever register a patient into their own facility.
    if payload.facility_id != actor_facility_id:
        raise ForbiddenError(
            f"actor's facility {actor_facility_id} may not register a patient "
            f"into facility {payload.facility_id}"
        )

    patient = Patient(
        facility_id=payload.facility_id,
        full_name=payload.full_name,
        phone_e164=payload.phone_e164,
        preferred_language=payload.preferred_language,
        date_of_birth=payload.date_of_birth,
        diagnosis=payload.diagnosis,
        discharged_on=payload.discharged_on,
        treating_user_id=payload.treating_user_id,
    )
    session.add(patient)
    session.flush()  # populate patient.id (server-side gen_random_uuid())

    programme = CareProgramme(
        patient_id=patient.id,
        starts_on=payload.starts_on,
        ends_on=payload.ends_on,
    )
    session.add(programme)
    session.flush()

    patient_read = PatientRead.model_validate(patient)
    programme_read = CareProgrammeRead.model_validate(programme)

    record_audit_event(
        session,
        actor_kind="user",
        actor_id=actor_user_id,
        patient_id=patient.id,
        event_type="patient.registered",
        subject_table="patients",
        subject_id=patient.id,
        after=patient_read.model_dump(mode="json"),
    )
    record_audit_event(
        session,
        actor_kind="user",
        actor_id=actor_user_id,
        patient_id=patient.id,
        event_type="care_programme.created",
        subject_table="care_programmes",
        subject_id=programme.id,
        after=programme_read.model_dump(mode="json"),
    )

    return PatientOnboardingResult(patient=patient_read, programme=programme_read)


def update_preferred_language(
    session: Session,
    patient_id: uuid.UUID,
    *,
    language: LanguageCode,
    actor_kind: str,
    actor_id: uuid.UUID | None,
) -> PatientRead:
    """CV-12: persist a mid-call language switch as the patient's new default.

    ``actor_kind="patient"`` (not ``"user"``, every other call site's value)
    because this reflects the patient's own spoken instruction, not a staff
    decision — labeling only, unrelated to which dependency resolved the
    session. The HTTP route (``api/routers/patients.py``) uses
    ``get_actor_context`` like every other route, because this function does
    ``session.get(Patient, ...)`` against an RLS-scoped table (DB-05) that
    needs ``app.current_facility_id`` set or it 404s even for a real patient.
    voice-runner itself never calls this over HTTP — it calls this function
    directly, in-process, with its own ``Session`` (see
    ``voice_runner/persistence.py``) — so there is no real "impersonation"
    scenario for the HTTP route to protect against.
    """
    patient = session.get(Patient, patient_id)
    if patient is None:
        raise NotFoundError(f"patient {patient_id} not found")

    before = PatientRead.model_validate(patient).model_dump(mode="json")
    patient.preferred_language = language
    session.flush()
    after = PatientRead.model_validate(patient).model_dump(mode="json")

    record_audit_event(
        session,
        actor_kind=actor_kind,
        actor_id=actor_id,
        patient_id=patient.id,
        event_type="patient.preferred_language_changed",
        subject_table="patients",
        subject_id=patient.id,
        before=before,
        after=after,
    )
    return PatientRead.model_validate(patient)
