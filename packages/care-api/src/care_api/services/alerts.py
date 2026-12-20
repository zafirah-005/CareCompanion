"""ES-04..08: the alert lifecycle.

``alerts`` is an immutable creation row (only ``state``/``closed_*`` ever
change, and only through the transitions below) plus an ``alert_events``
stream that is the append-only record of everything that happened to it —
mirroring ``audit_log``'s own append-only discipline, but scoped to one alert
and readable without joining audit_log. Every function here that changes an
alert's state also writes both an ``AlertEvent`` (the alert's own history) and
an ``audit_log`` row (GV-03: no exceptions).

Closure requires a named user (ES-07) — ``close_alert``'s ``closed_by_user_id``
has no default and is never optional, so there is no code path that closes an
alert without one.
"""

from __future__ import annotations

import datetime
import uuid

from sqlalchemy.orm import Session

import rules_engine
from care_api.db.enums import AlertSeverity, AlertState
from care_api.db.models import Alert, AlertEvent
from care_api.schemas.events import AlertActionKind, AlertEventRead, AlertRead
from care_api.services.audit import record_audit_event
from care_api.services.errors import (
    AlertActionRequiresNoteError,
    AlertAlreadyClosedError,
    AlertNotOpenError,
    NotFoundError,
)
from care_api.services.fact_snapshot import fact_snapshot_to_json
from care_api.services.rules import ApplicableRuleVersion

__all__ = [
    "AlertActionKind",
    "acknowledge_alert",
    "add_alert_event",
    "close_alert",
    "record_alert",
    "record_alert_action",
]


def record_alert(
    session: Session,
    *,
    engine_alert: rules_engine.Alert,
    rule_version: ApplicableRuleVersion,
    triggered_by_call_id: uuid.UUID | None = None,
) -> AlertRead:
    """Persist one alert the pure engine produced (ES-05: the fact snapshot
    that produced it is frozen onto the row, unchanged, for replay/audit)."""
    alert = Alert(
        patient_id=engine_alert.patient_id,
        rule_version_id=rule_version.db_id,
        severity=AlertSeverity(engine_alert.severity.value),
        fact_snapshot=fact_snapshot_to_json(engine_alert.fact_snapshot),
        triggered_by_call_id=triggered_by_call_id,
        sla_due_at=engine_alert.sla_due_at,
    )
    session.add(alert)
    session.flush()

    alert_read = AlertRead.model_validate(alert)
    record_audit_event(
        session,
        actor_kind="system",
        actor_id=None,
        patient_id=alert.patient_id,
        event_type="alert.triggered",
        subject_table="alerts",
        subject_id=alert.id,
        after=alert_read.model_dump(mode="json"),
    )
    _add_event(
        session,
        alert_id=alert.id,
        kind="triggered",
        note=f"rule={engine_alert.rule_id} v{engine_alert.rule_version}",
    )
    return AlertRead.model_validate(alert)


def add_alert_event(
    session: Session,
    *,
    alert_id: uuid.UUID,
    kind: str,
    actor_user_id: uuid.UUID | None = None,
    actor_caregiver_id: uuid.UUID | None = None,
    note: str | None = None,
) -> AlertEventRead:
    """The generic append (notified/delivered/escalated/...) — used by
    ``notifier`` for every step of delivery that isn't itself an acknowledge
    or close (those have their own functions below, since they also move
    ``alerts.state``)."""
    if session.get(Alert, alert_id) is None:
        raise NotFoundError(f"alert {alert_id} not found")
    event = _add_event(
        session,
        alert_id=alert_id,
        kind=kind,
        actor_user_id=actor_user_id,
        actor_caregiver_id=actor_caregiver_id,
        note=note,
    )
    record_audit_event(
        session,
        actor_kind="user" if actor_user_id else ("caregiver" if actor_caregiver_id else "system"),
        actor_id=actor_user_id or actor_caregiver_id,
        patient_id=None,
        event_type=f"alert.{kind}",
        subject_table="alert_events",
        subject_id=event.id,
        after=AlertEventRead.model_validate(event).model_dump(mode="json"),
    )
    return AlertEventRead.model_validate(event)


def acknowledge_alert(
    session: Session,
    *,
    alert_id: uuid.UUID,
    now: datetime.datetime,
    actor_user_id: uuid.UUID | None = None,
    actor_caregiver_id: uuid.UUID | None = None,
) -> AlertRead:
    """ES-06: the first acknowledgement wins and stops further escalation
    (``notifier.escalation`` only escalates alerts still in ``open``)."""
    alert = _get_or_404(session, alert_id)
    if alert.state is not AlertState.OPEN:
        raise AlertNotOpenError(f"alert {alert_id} is {alert.state.value}, not open")

    before = AlertRead.model_validate(alert).model_dump(mode="json")
    alert.state = AlertState.ACKNOWLEDGED
    session.flush()

    record_audit_event(
        session,
        actor_kind="user" if actor_user_id else "caregiver",
        actor_id=actor_user_id or actor_caregiver_id,
        patient_id=alert.patient_id,
        event_type="alert.acknowledged",
        subject_table="alerts",
        subject_id=alert.id,
        before=before,
        after=AlertRead.model_validate(alert).model_dump(mode="json"),
    )
    _add_event(
        session,
        alert_id=alert.id,
        kind="acknowledged",
        actor_user_id=actor_user_id,
        actor_caregiver_id=actor_caregiver_id,
    )
    return AlertRead.model_validate(alert)


def close_alert(
    session: Session,
    *,
    alert_id: uuid.UUID,
    closed_by_user_id: uuid.UUID,
    now: datetime.datetime,
    note: str | None = None,
) -> AlertRead:
    """ES-07: closure requires a named user — ``closed_by_user_id`` is a
    required keyword, not optional, so there is no call site that can omit
    it. Closure is terminal: an already-closed alert cannot be closed again.
    """
    alert = _get_or_404(session, alert_id)
    if alert.state is AlertState.CLOSED:
        raise AlertAlreadyClosedError(f"alert {alert_id} is already closed")

    before = AlertRead.model_validate(alert).model_dump(mode="json")
    alert.state = AlertState.CLOSED
    alert.closed_by_user_id = closed_by_user_id
    alert.closed_at = now
    session.flush()

    record_audit_event(
        session,
        actor_kind="user",
        actor_id=closed_by_user_id,
        patient_id=alert.patient_id,
        event_type="alert.closed",
        subject_table="alerts",
        subject_id=alert.id,
        before=before,
        after=AlertRead.model_validate(alert).model_dump(mode="json"),
    )
    _add_event(
        session, alert_id=alert.id, kind="closed", actor_user_id=closed_by_user_id, note=note
    )
    return AlertRead.model_validate(alert)


def record_alert_action(
    session: Session,
    *,
    alert_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    action: AlertActionKind,
    note: str | None,
    now: datetime.datetime,
) -> AlertRead:
    """Phase 4 §2: what the care team *did* about an alert — distinct from
    ``acknowledge_alert`` (saw it) and ``close_alert`` (done with it, ES-07's
    named-user requirement). Legal from ``open``, ``acknowledged`` or
    ``actioned`` (re-actioning is a normal sequence, e.g. "called caregiver"
    then later "escalated to doctor"); only ``closed`` is terminal. Never
    closes the alert itself — that stays a separate, explicit call.
    """
    # `now` is accepted for symmetry with `acknowledge_alert`/`close_alert`
    # (and so a future caller needing a timestamp on the row has an obvious
    # place to add it) but isn't written anywhere yet — actioning has no
    # `*_at` column of its own, unlike `closed_at`.
    del now

    if action is AlertActionKind.OTHER and not note:
        raise AlertActionRequiresNoteError("note is required when action='other'")

    alert = _get_or_404(session, alert_id)
    if alert.state is AlertState.CLOSED:
        raise AlertAlreadyClosedError(f"alert {alert_id} is already closed")

    before = AlertRead.model_validate(alert).model_dump(mode="json")
    alert.state = AlertState.ACTIONED
    session.flush()

    record_audit_event(
        session,
        actor_kind="user",
        actor_id=actor_user_id,
        patient_id=alert.patient_id,
        event_type="alert.actioned",
        subject_table="alerts",
        subject_id=alert.id,
        before=before,
        after=AlertRead.model_validate(alert).model_dump(mode="json"),
    )
    _add_event(
        session,
        alert_id=alert.id,
        kind="actioned",
        actor_user_id=actor_user_id,
        note=note or action.value,
    )
    return AlertRead.model_validate(alert)


def _get_or_404(session: Session, alert_id: uuid.UUID) -> Alert:
    alert = session.get(Alert, alert_id)
    if alert is None:
        raise NotFoundError(f"alert {alert_id} not found")
    return alert


def _add_event(
    session: Session,
    *,
    alert_id: uuid.UUID,
    kind: str,
    actor_user_id: uuid.UUID | None = None,
    actor_caregiver_id: uuid.UUID | None = None,
    note: str | None = None,
) -> AlertEvent:
    event = AlertEvent(
        alert_id=alert_id,
        kind=kind,
        actor_user_id=actor_user_id,
        actor_caregiver_id=actor_caregiver_id,
        note=note,
    )
    session.add(event)
    session.flush()
    return event


