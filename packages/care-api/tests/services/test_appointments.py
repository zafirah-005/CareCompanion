"""AP-03/AP-04: recording an appointment's attendance-confirmation RSVP, and
the care-team task a reschedule request creates. ``Appointment`` is seeded
directly via ``add_appointment`` first, exactly as ``test_dose.py`` seeds
Medication+MedicationSchedule before exercising ``dose.py``.
"""

from __future__ import annotations

import datetime
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import AppointmentState
from care_api.db.models import AuditLog, Notification
from care_api.schemas.care_plan import AppointmentCreate, AppointmentRead
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.services.appointments import record_appointment_response
from care_api.services.care_plan import add_appointment
from care_api.services.errors import NotFoundError

_SCHEDULED_FOR = datetime.datetime(2026, 9, 10, 10, 0, tzinfo=datetime.UTC)
_REQUESTED_AT = datetime.datetime(2026, 9, 6, 8, 0, tzinfo=datetime.UTC)


@pytest.fixture
def appointment(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> AppointmentRead:
    return add_appointment(
        db_session,
        AppointmentCreate(
            programme_id=registered_patient.programme.id,
            kind="follow_up",
            scheduled_for=_SCHEDULED_FOR,
            location="Ward 4 OPD",
        ),
        actor_user_id=actor_user_id,
    )


def test_confirmed_transitions_state_and_writes_no_notification(
    db_session: Session, appointment: AppointmentRead, actor_user_id: uuid.UUID
) -> None:
    result = record_appointment_response(
        db_session,
        appointment.id,
        outcome="confirmed",
        requested_at=_REQUESTED_AT,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    assert result.state is AppointmentState.CONFIRMED

    notifications = db_session.execute(select(Notification)).scalars().all()
    assert notifications == []

    audit_events = (
        db_session.execute(
            select(AuditLog.event_type).where(
                AuditLog.subject_table == "appointments",
                AuditLog.subject_id == appointment.id,
                AuditLog.event_type != "appointment.added",
            )
        )
        .scalars()
        .all()
    )
    assert audit_events == ["appointment.confirmed"]


def test_declined_transitions_state_and_writes_no_notification(
    db_session: Session, appointment: AppointmentRead, actor_user_id: uuid.UUID
) -> None:
    result = record_appointment_response(
        db_session,
        appointment.id,
        outcome="declined",
        requested_at=_REQUESTED_AT,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    assert result.state is AppointmentState.DECLINED

    notifications = db_session.execute(select(Notification)).scalars().all()
    assert notifications == []

    audit_events = (
        db_session.execute(
            select(AuditLog.event_type).where(
                AuditLog.subject_table == "appointments",
                AuditLog.subject_id == appointment.id,
                AuditLog.event_type != "appointment.added",
            )
        )
        .scalars()
        .all()
    )
    assert audit_events == ["appointment.declined"]


def test_reschedule_requested_transitions_state_and_writes_a_notification(
    db_session: Session, appointment: AppointmentRead, actor_user_id: uuid.UUID
) -> None:
    result = record_appointment_response(
        db_session,
        appointment.id,
        outcome="reschedule_requested",
        requested_at=_REQUESTED_AT,
        actor_kind="patient",
        actor_id=actor_user_id,
    )

    assert result.state is AppointmentState.RESCHEDULE_REQUESTED

    notification = db_session.execute(select(Notification)).scalar_one()
    assert notification.channel == "dashboard"
    assert notification.recipient_user_id is None
    assert notification.recipient_caregiver_id is None
    assert "follow_up" in notification.body
    assert notification.sent_at == _REQUESTED_AT

    audit_events = set(
        db_session.execute(
            select(AuditLog.event_type, AuditLog.subject_table).where(
                AuditLog.subject_id.in_([appointment.id, notification.id])
            )
        ).all()
    )
    assert ("appointment.reschedule_requested", "appointments") in audit_events
    assert ("notification.created", "notifications") in audit_events


def test_record_appointment_response_for_an_unknown_appointment_is_not_found(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(NotFoundError):
        record_appointment_response(
            db_session,
            uuid.uuid4(),
            outcome="confirmed",
            requested_at=_REQUESTED_AT,
            actor_kind="patient",
            actor_id=actor_user_id,
        )
