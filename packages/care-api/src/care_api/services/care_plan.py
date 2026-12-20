"""ON-02: care-plan capture — medications, diet/hydration/activity/physiotherapy,
vitals to monitor, appointments — plus which of those components are activated.

``CARE_PLAN_COMPONENTS`` is the single vocabulary both this module (validating
``set_activated_components``) and ``services.activation`` (the ON-06 readiness
check) understand. "diet" from the onboarding prompt maps to ``kind="meal"``,
matching db/schema.sql's existing ``care_activities.kind`` values — no parallel
synonym.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.models import (
    Appointment,
    CareActivity,
    CareProgramme,
    Medication,
    MedicationSchedule,
    VitalsConfig,
)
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
from care_api.services.audit import record_audit_event
from care_api.services.errors import ConflictError, NotFoundError, UnknownCarePlanComponentError

ACTIVITY_KINDS: frozenset[str] = frozenset({"meal", "hydration", "activity", "physiotherapy"})
CARE_PLAN_COMPONENTS: frozenset[str] = ACTIVITY_KINDS | frozenset(
    {"medication", "vitals", "appointments"}
)


def add_medication(
    session: Session, payload: MedicationCreate, *, actor_user_id: uuid.UUID
) -> MedicationRead:
    # Look the programme up (and 404 cleanly) *before* inserting — otherwise an
    # unknown programme_id surfaces as a raw FK IntegrityError from flush().
    patient_id = _patient_id_for_programme(session, payload.programme_id)
    medication = Medication(
        programme_id=payload.programme_id,
        name=payload.name,
        spoken_names=payload.spoken_names,
        form=payload.form,
    )
    session.add(medication)
    session.flush()
    read = MedicationRead.model_validate(medication)
    record_audit_event(
        session,
        actor_kind="user",
        actor_id=actor_user_id,
        patient_id=patient_id,
        event_type="medication.added",
        subject_table="medications",
        subject_id=medication.id,
        after=read.model_dump(mode="json"),
    )
    return read


def add_medication_schedule(
    session: Session,
    medication_id: uuid.UUID,
    payload: MedicationScheduleCreate,
    *,
    actor_user_id: uuid.UUID,
) -> MedicationScheduleRead:
    medication = session.get(Medication, medication_id)
    if medication is None:
        raise NotFoundError(f"medication {medication_id} not found")
    patient_id = _patient_id_for_programme(session, medication.programme_id)

    # MD-09: a prescription change closes out whichever schedule is currently
    # open, so two "current" (effective_to IS NULL) schedules for the same
    # medication can never coexist — the invariant _has_current_medication
    # (ON-06) and dose-level adherence both rely on.
    current = session.execute(
        select(MedicationSchedule).where(
            MedicationSchedule.medication_id == medication_id,
            MedicationSchedule.effective_to.is_(None),
        )
    ).scalar_one_or_none()
    if current is not None:
        if payload.effective_from < current.effective_from:
            raise ConflictError(
                "new schedule's effective_from precedes the current schedule's effective_from"
            )
        before = MedicationScheduleRead.model_validate(current).model_dump(mode="json")
        current.effective_to = payload.effective_from
        session.flush()
        after = MedicationScheduleRead.model_validate(current).model_dump(mode="json")
        record_audit_event(
            session,
            actor_kind="user",
            actor_id=actor_user_id,
            patient_id=patient_id,
            event_type="medication_schedule.superseded",
            subject_table="medication_schedules",
            subject_id=current.id,
            before=before,
            after=after,
        )

    schedule = MedicationSchedule(
        medication_id=medication_id,
        quantity=payload.quantity,
        times_of_day=payload.times_of_day,
        deferral_window_minutes=payload.deferral_window_minutes,
        max_deferrals=payload.max_deferrals,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
    )
    session.add(schedule)
    session.flush()
    read = MedicationScheduleRead.model_validate(schedule)
    record_audit_event(
        session,
        actor_kind="user",
        actor_id=actor_user_id,
        patient_id=patient_id,
        event_type="medication_schedule.added",
        subject_table="medication_schedules",
        subject_id=schedule.id,
        after=read.model_dump(mode="json"),
    )
    return read


def add_care_activity(
    session: Session, payload: CareActivityCreate, *, actor_user_id: uuid.UUID
) -> CareActivityRead:
    if payload.kind not in ACTIVITY_KINDS:
        raise UnknownCarePlanComponentError(
            f"'{payload.kind}' is not one of {sorted(ACTIVITY_KINDS)}"
        )
    patient_id = _patient_id_for_programme(session, payload.programme_id)
    activity = CareActivity(
        programme_id=payload.programme_id,
        kind=payload.kind,
        target=payload.target,
        times_of_day=payload.times_of_day,
    )
    session.add(activity)
    session.flush()
    read = CareActivityRead.model_validate(activity)
    record_audit_event(
        session,
        actor_kind="user",
        actor_id=actor_user_id,
        patient_id=patient_id,
        event_type="care_activity.added",
        subject_table="care_activities",
        subject_id=activity.id,
        after=read.model_dump(mode="json"),
    )
    return read


def add_vitals_config(
    session: Session, payload: VitalsConfigCreate, *, actor_user_id: uuid.UUID
) -> VitalsConfigRead:
    patient_id = _patient_id_for_programme(session, payload.programme_id)
    config = VitalsConfig(
        programme_id=payload.programme_id,
        vital=payload.vital,
        unit=payload.unit,
        plausible_min=payload.plausible_min,
        plausible_max=payload.plausible_max,
        set_by_user_id=payload.set_by_user_id,
    )
    session.add(config)
    session.flush()
    read = VitalsConfigRead.model_validate(config)
    record_audit_event(
        session,
        actor_kind="user",
        actor_id=actor_user_id,
        patient_id=patient_id,
        event_type="vitals_config.added",
        subject_table="vitals_config",
        subject_id=config.id,
        after=read.model_dump(mode="json"),
    )
    return read


def add_appointment(
    session: Session, payload: AppointmentCreate, *, actor_user_id: uuid.UUID
) -> AppointmentRead:
    patient_id = _patient_id_for_programme(session, payload.programme_id)
    appointment = Appointment(
        programme_id=payload.programme_id,
        kind=payload.kind,
        scheduled_for=payload.scheduled_for,
        location=payload.location,
        preparation=payload.preparation,
        lead_time_hours=payload.lead_time_hours,
        state=payload.state,
    )
    session.add(appointment)
    session.flush()
    read = AppointmentRead.model_validate(appointment)
    record_audit_event(
        session,
        actor_kind="user",
        actor_id=actor_user_id,
        patient_id=patient_id,
        event_type="appointment.added",
        subject_table="appointments",
        subject_id=appointment.id,
        after=read.model_dump(mode="json"),
    )
    return read


def set_activated_components(
    session: Session,
    programme_id: uuid.UUID,
    components: Sequence[str],
    *,
    actor_user_id: uuid.UUID,
) -> CareProgrammeRead:
    unknown = sorted(set(components) - CARE_PLAN_COMPONENTS)
    if unknown:
        raise UnknownCarePlanComponentError(
            f"unknown care-plan component(s) {unknown}; expected a subset of "
            f"{sorted(CARE_PLAN_COMPONENTS)}"
        )
    programme = session.get(CareProgramme, programme_id)
    if programme is None:
        raise NotFoundError(f"care programme {programme_id} not found")

    before = CareProgrammeRead.model_validate(programme).model_dump(mode="json")
    programme.activated_components = list(components)
    session.flush()
    after = CareProgrammeRead.model_validate(programme).model_dump(mode="json")

    record_audit_event(
        session,
        actor_kind="user",
        actor_id=actor_user_id,
        patient_id=programme.patient_id,
        event_type="care_programme.activated_components_set",
        subject_table="care_programmes",
        subject_id=programme.id,
        before=before,
        after=after,
    )
    return CareProgrammeRead.model_validate(programme)


def _patient_id_for_programme(session: Session, programme_id: uuid.UUID) -> uuid.UUID:
    programme = session.get(CareProgramme, programme_id)
    if programme is None:
        raise NotFoundError(f"care programme {programme_id} not found")
    return programme.patient_id


# --------------------------------------------------------------------------- #
# Phase 4 §3: care-plan reads for the dashboard's consolidated patient view.
# No write path needed these before now, so this is the first read side of
# this module — each scoped by the patient's care_programmes, mirroring
# _patient_id_for_programme's join in reverse (patient_id -> programmes ->
# component). RLS (migration 0005) already limits which patients/programmes
# are visible at all; these queries add the patient_id filter on top of that.
# --------------------------------------------------------------------------- #


def list_medications_for_patient(session: Session, patient_id: uuid.UUID) -> Sequence[Medication]:
    return (
        session.execute(
            select(Medication)
            .join(CareProgramme, CareProgramme.id == Medication.programme_id)
            .where(CareProgramme.patient_id == patient_id)
        )
        .scalars()
        .all()
    )


def list_medication_schedules(
    session: Session, medication_id: uuid.UUID
) -> Sequence[MedicationSchedule]:
    return (
        session.execute(
            select(MedicationSchedule)
            .where(MedicationSchedule.medication_id == medication_id)
            .order_by(MedicationSchedule.effective_from)
        )
        .scalars()
        .all()
    )


def list_care_activities_for_patient(
    session: Session, patient_id: uuid.UUID
) -> Sequence[CareActivity]:
    return (
        session.execute(
            select(CareActivity)
            .join(CareProgramme, CareProgramme.id == CareActivity.programme_id)
            .where(CareProgramme.patient_id == patient_id)
        )
        .scalars()
        .all()
    )


def list_vitals_config_for_patient(
    session: Session, patient_id: uuid.UUID
) -> Sequence[VitalsConfig]:
    return (
        session.execute(
            select(VitalsConfig)
            .join(CareProgramme, CareProgramme.id == VitalsConfig.programme_id)
            .where(CareProgramme.patient_id == patient_id)
        )
        .scalars()
        .all()
    )
