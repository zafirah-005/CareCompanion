"""4.3: confirm a consent withdrawal to the patient themselves, over SMS.

Deliberately independent of ``notifier`` — that package's own stated scope
is caregiver/care-team delivery (CLAUDE.md's architecture table), and
``notifier`` already depends on ``care-api`` (it reads care-api's models to
resolve consented recipients); care-api depending back on notifier would be
this monorepo's first dependency cycle — care-api's own pyproject.toml
comment is explicit that dialogue-engine "stays a dependency-free leaf
either way, no cycle," and every other package here holds that same
discipline. A patient's own confirmation SMS is a small enough concern to
duplicate the Protocol-behind-every-external-provider shape locally rather
than introduce that cycle.
"""

from __future__ import annotations

import datetime
import uuid
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.orm import Session

from care_api.db.enums import ConsentPurpose
from care_api.db.models import Notification, Patient
from care_api.schemas.events import NotificationRead
from care_api.services.audit import record_audit_event


@dataclass(frozen=True)
class DeliveryReceipt:
    delivered: bool


class PatientSmsChannel(Protocol):
    def send(self, *, to: str, body: str) -> DeliveryReceipt:
        """Never raises for an ordinary delivery failure — that is
        ``DeliveryReceipt(delivered=False)``, not an exception."""
        ...  # pragma: no cover - Protocol stub body, never executed


class StubPatientSmsChannel:
    """No SMS account exists yet (``.env.example`` has no patient-SMS
    provider configured) — reports every send as delivered so the
    confirm-to-the-patient step is exercisable end-to-end before a real
    provider is wired in, same posture as ``notifier.channels.StubSmsChannel``."""

    def send(self, *, to: str, body: str) -> DeliveryReceipt:
        del to, body
        return DeliveryReceipt(delivered=True)


DEFAULT_PATIENT_SMS_CHANNEL: PatientSmsChannel = StubPatientSmsChannel()


def _render_withdrawal_confirmation(*, purpose_value: str) -> str:
    return (
        f"We have recorded your request to withdraw consent for '{purpose_value}'. "
        f"We will stop accordingly. If this was not you, please contact your care team."
    )


def confirm_consent_withdrawal(
    session: Session,
    *,
    patient_id: uuid.UUID,
    purpose: ConsentPurpose,
    now: datetime.datetime,
    channel: PatientSmsChannel = DEFAULT_PATIENT_SMS_CHANNEL,
) -> NotificationRead | None:
    """Called from ``services.consent.capture_consent`` right after a
    withdrawal is written. ``None`` (patient row not found) is defensive
    only — ``capture_consent`` already 404s before this runs if the patient
    doesn't exist."""
    patient = session.get(Patient, patient_id)
    if patient is None:  # pragma: no cover - capture_consent already validated this
        return None

    body = _render_withdrawal_confirmation(purpose_value=purpose.value)
    receipt = channel.send(to=patient.phone_e164, body=body)

    notification = Notification(
        alert_id=None,
        patient_id=patient_id,
        channel="sms",
        body=body,
        sent_at=now,
        delivered_at=now if receipt.delivered else None,
    )
    session.add(notification)
    session.flush()
    record_audit_event(
        session,
        actor_kind="system",
        actor_id=None,
        patient_id=patient_id,
        event_type="notification.consent_withdrawal_confirmed",
        subject_table="notifications",
        subject_id=notification.id,
        after=NotificationRead.model_validate(notification).model_dump(mode="json"),
    )
    return NotificationRead.model_validate(notification)
