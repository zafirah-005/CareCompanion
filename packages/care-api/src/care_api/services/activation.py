"""ON-06: a programme cannot activate until care plan, contact number and
consent are all complete. This module is the gate.

``check_activation_readiness`` is a pure read — call it as often as you like
(e.g. from a dashboard "what's blocking this patient" view) without side
effects. ``activate_programme`` is the only function that changes state.
"""

from __future__ import annotations

import datetime
import functools
import uuid
from collections.abc import Callable

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import ConsentPurpose, ConsentState, ProgrammeStatus
from care_api.db.models import (
    Appointment,
    CareActivity,
    Caregiver,
    CareProgramme,
    Consent,
    Medication,
    MedicationSchedule,
    Patient,
    VitalsConfig,
)
from care_api.schemas.care_plan import CareProgrammeRead
from care_api.schemas.common import E164_PATTERN
from care_api.services.audit import record_audit_event
from care_api.services.care_plan import ACTIVITY_KINDS, CARE_PLAN_COMPONENTS
from care_api.services.errors import ActivationBlockedError, NotFoundError, ProgrammeNotDraftError

# voice_contact and data_processing are unconditional: the product cannot call a
# patient or process what they say without them.
_ALWAYS_REQUIRED_PURPOSES = frozenset(
    {ConsentPurpose.VOICE_CONTACT, ConsentPurpose.DATA_PROCESSING}
)


class ActivationReadiness(BaseModel):
    """What ON-06 checks, spelled out so a caller sees exactly what's missing."""

    ready: bool
    has_activated_components: bool
    missing_care_plan_components: list[str]
    contact_number_complete: bool
    missing_consent_purposes: list[ConsentPurpose]


def _has_current_medication(session: Session, programme_id: uuid.UUID) -> bool:
    stmt = (
        select(Medication.id)
        .join(MedicationSchedule, MedicationSchedule.medication_id == Medication.id)
        .where(
            Medication.programme_id == programme_id,
            MedicationSchedule.effective_to.is_(None),  # MD-09: a *current* schedule
        )
        .limit(1)
    )
    return session.execute(stmt).first() is not None


def _has_activity_of_kind(session: Session, programme_id: uuid.UUID, kind: str) -> bool:
    stmt = (
        select(CareActivity.id)
        .where(CareActivity.programme_id == programme_id, CareActivity.kind == kind)
        .limit(1)
    )
    return session.execute(stmt).first() is not None


def _has_vitals_config(session: Session, programme_id: uuid.UUID) -> bool:
    stmt = select(VitalsConfig.id).where(VitalsConfig.programme_id == programme_id).limit(1)
    return session.execute(stmt).first() is not None


def _has_appointment(session: Session, programme_id: uuid.UUID) -> bool:
    stmt = select(Appointment.id).where(Appointment.programme_id == programme_id).limit(1)
    return session.execute(stmt).first() is not None


_COMPONENT_HAS_DATA: dict[str, Callable[[Session, uuid.UUID], bool]] = {
    "medication": _has_current_medication,
    "vitals": _has_vitals_config,
    "appointments": _has_appointment,
    **{kind: functools.partial(_has_activity_of_kind, kind=kind) for kind in ACTIVITY_KINDS},
}
assert set(_COMPONENT_HAS_DATA) == CARE_PLAN_COMPONENTS  # kept in lock-step, see care_plan.py


def _current_granted_purposes(session: Session, patient_id: uuid.UUID) -> set[ConsentPurpose]:
    # `consents` holds exactly one (current-state) row per (patient, purpose) —
    # see services/consent.py — so this is a direct read, no "latest row" logic.
    stmt = select(Consent.purpose).where(
        Consent.patient_id == patient_id, Consent.state == ConsentState.GRANTED
    )
    return set(session.execute(stmt).scalars())


def _required_consent_purposes(
    programme: CareProgramme, has_caregiver: bool
) -> set[ConsentPurpose]:
    required = set(_ALWAYS_REQUIRED_PURPOSES)
    # Recording is the default (docs/architecture.md: every call is sealed to
    # object-lock storage); a programme opts OUT via call_config.recording_enabled=false.
    if programme.call_config.get("recording_enabled") is not False:
        required.add(ConsentPurpose.CALL_RECORDING)
    if has_caregiver:
        required.add(ConsentPurpose.CAREGIVER_DISCLOSURE)
    return required


def check_activation_readiness(session: Session, programme_id: uuid.UUID) -> ActivationReadiness:
    programme = session.get(CareProgramme, programme_id)
    if programme is None:
        raise NotFoundError(f"care programme {programme_id} not found")
    patient = session.get(Patient, programme.patient_id)
    if patient is None:  # pragma: no cover - FK guarantees this, defensive only
        raise NotFoundError(f"patient {programme.patient_id} not found")

    activated = set(programme.activated_components)
    missing_components = sorted(
        kind for kind in activated if not _COMPONENT_HAS_DATA[kind](session, programme_id)
    )

    contact_number_complete = bool(E164_PATTERN.match(patient.phone_e164 or ""))

    has_caregiver_stmt = select(Caregiver.id).where(Caregiver.patient_id == patient.id).limit(1)
    has_caregiver = session.execute(has_caregiver_stmt).first() is not None
    granted = _current_granted_purposes(session, patient.id)
    required = _required_consent_purposes(programme, has_caregiver)
    missing_consent = sorted(required - granted, key=lambda p: p.value)

    has_activated_components = bool(activated)
    ready = (
        has_activated_components
        and not missing_components
        and contact_number_complete
        and not missing_consent
    )
    return ActivationReadiness(
        ready=ready,
        has_activated_components=has_activated_components,
        missing_care_plan_components=missing_components,
        contact_number_complete=contact_number_complete,
        missing_consent_purposes=missing_consent,
    )


def activate_programme(
    session: Session, programme_id: uuid.UUID, *, actor_user_id: uuid.UUID
) -> CareProgrammeRead:
    programme = session.get(CareProgramme, programme_id)
    if programme is None:
        raise NotFoundError(f"care programme {programme_id} not found")
    if programme.status != ProgrammeStatus.DRAFT:
        raise ProgrammeNotDraftError(f"programme is '{programme.status.value}', not 'draft'")

    readiness = check_activation_readiness(session, programme_id)
    if not readiness.ready:
        raise ActivationBlockedError(readiness)

    before = CareProgrammeRead.model_validate(programme).model_dump(mode="json")
    programme.status = ProgrammeStatus.ACTIVE
    programme.activated_at = datetime.datetime.now(datetime.UTC)
    session.flush()
    after = CareProgrammeRead.model_validate(programme).model_dump(mode="json")

    record_audit_event(
        session,
        actor_kind="user",
        actor_id=actor_user_id,
        patient_id=programme.patient_id,
        event_type="care_programme.activated",
        subject_table="care_programmes",
        subject_id=programme.id,
        before=before,
        after=after,
    )
    return CareProgrammeRead.model_validate(programme)
