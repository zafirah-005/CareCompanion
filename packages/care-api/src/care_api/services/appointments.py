"""AP-03/AP-04: recording an appointment's attendance-confirmation RSVP —
confirmed, declined, or a reschedule request — and the care-team task a
reschedule request creates.

The rescheduling task is unconditional in this phase: no connected
scheduling/calendar system exists yet (``scheduler`` is an empty package
stub), so a reschedule request always creates a ``Notification``-based task
for the care team rather than branching on "did a connected system handle
it" — there is nothing yet that could.
"""

from __future__ import annotations

import datetime
import uuid
from collections.abc import Sequence
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import AppointmentState
from care_api.db.models import Appointment, CareProgramme, Notification
from care_api.schemas.care_plan import AppointmentRead
from care_api.schemas.events import NotificationRead
from care_api.services.audit import record_audit_event
from care_api.services.care_plan import _patient_id_for_programme
from care_api.services.errors import NotFoundError

_OUTCOME_STATES: dict[str, AppointmentState] = {
    "confirmed": AppointmentState.CONFIRMED,
    "declined": AppointmentState.DECLINED,
    "reschedule_requested": AppointmentState.RESCHEDULE_REQUESTED,
}


def record_appointment_response(
    session: Session,
    appointment_id: uuid.UUID,
    *,
    outcome: Literal["confirmed", "declined", "reschedule_requested"],
    requested_at: datetime.datetime,
    actor_kind: str,
    actor_id: uuid.UUID | None,
) -> AppointmentRead:
    """AP-03/AP-04: loads the ``Appointment`` (``NotFoundError`` if missing),
    transitions ``.state`` to the matching ``AppointmentState``.

    For ``reschedule_requested`` specifically (AP-04): also inserts a
    ``Notification`` row (``channel="dashboard"``, ``recipient_user_id=None``,
    ``recipient_caregiver_id=None`` — no care-team-role addressing concept
    exists in the schema yet, same gap MD-07's ``ContentGap`` reuse didn't
    need to solve either) with a fixed templated body naming the appointment,
    and writes a SECOND audit event (``"notification.created"``) alongside
    ``"appointment.reschedule_requested"`` — mirrors ``defer_dose``'s
    two-events-for-one-call-when-something-extra-happens pattern.

    ``outcome="declined"`` with no reschedule request just transitions state;
    no notification. "PENDING" (no answer) is a documented no-op at the
    caller level: this function is simply not called when
    ``observe_appointment_checkin`` reports PENDING, since ``Appointment`` has
    no per-attempt row to write NOT_CAPTURED onto.
    """
    appointment = session.get(Appointment, appointment_id)
    if appointment is None:
        raise NotFoundError(f"appointment {appointment_id} not found")
    patient_id = _patient_id_for_programme(session, appointment.programme_id)

    before = AppointmentRead.model_validate(appointment).model_dump(mode="json")
    appointment.state = _OUTCOME_STATES[outcome]
    session.flush()
    after = AppointmentRead.model_validate(appointment).model_dump(mode="json")

    record_audit_event(
        session,
        actor_kind=actor_kind,
        actor_id=actor_id,
        patient_id=patient_id,
        event_type=f"appointment.{outcome}",
        subject_table="appointments",
        subject_id=appointment.id,
        before=before,
        after=after,
    )

    if outcome == "reschedule_requested":
        notification = Notification(
            alert_id=None,
            patient_id=patient_id,
            recipient_caregiver_id=None,
            recipient_user_id=None,
            channel="dashboard",
            body=(
                f"Patient requested to reschedule their {appointment.kind} appointment "
                f"scheduled for {appointment.scheduled_for.isoformat()}."
            ),
            sent_at=requested_at,
        )
        session.add(notification)
        session.flush()
        notification_read = NotificationRead.model_validate(notification)
        record_audit_event(
            session,
            actor_kind=actor_kind,
            actor_id=actor_id,
            patient_id=patient_id,
            event_type="notification.created",
            subject_table="notifications",
            subject_id=notification.id,
            after=notification_read.model_dump(mode="json"),
        )

    return AppointmentRead.model_validate(appointment)


#: AP-03/AP-04 terminal outcomes — an appointment that has already been
#: declined, attended or missed is resolved, not upcoming, even if
#: scheduled_for is technically still in the future (e.g. a same-day decline).
_UPCOMING_STATES: frozenset[AppointmentState] = frozenset(
    {
        AppointmentState.SCHEDULED,
        AppointmentState.CONFIRMED,
        AppointmentState.UNCERTAIN,
        AppointmentState.RESCHEDULE_REQUESTED,
    }
)


def list_upcoming_appointments(
    session: Session, patient_id: uuid.UUID, *, now: datetime.datetime
) -> Sequence[Appointment]:
    """Phase 4 §3: an appointments-domain read, kept here (not in
    ``services/dashboard.py``) so that module stays a pure composition layer.
    Reused by both the patient-summary "next appointment" field and the
    consolidated patient view's "upcoming follow-ups" section.
    """
    return (
        session.execute(
            select(Appointment)
            .join(CareProgramme, CareProgramme.id == Appointment.programme_id)
            .where(
                CareProgramme.patient_id == patient_id,
                Appointment.scheduled_for >= now,
                Appointment.state.in_(_UPCOMING_STATES),
            )
            .order_by(Appointment.scheduled_for)
        )
        .scalars()
        .all()
    )
