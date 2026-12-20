"""The I/O half of the alert lifecycle's delivery: one entry point,
``dispatch_alert``, used both right after an alert is created (stage 0) and by
``run_escalation_sweep`` for every later stage — ``escalation.decide_escalation``
doesn't distinguish the two, so neither does this module.

Every path here that changes anything writes through
``care_api.services.alerts`` (for the ``alert_events`` stream + audit_log) or
its own explicit ``record_audit_event`` call for the one row type
``alerts`` doesn't own — ``notifications`` (GV-03: no exceptions).

``run_escalation_sweep`` is a plain callable, not a scheduler: CLAUDE.md's
architecture wants an acknowledgement SLA timer on Temporal, but
``packages/scheduler`` (which owns Temporal workflows) hasn't been built yet
(docs/phases.md, 3.3). This is the function a Temporal timer should call once
it exists; until then, invoke it from a cron job.
"""

from __future__ import annotations

import datetime
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import AlertSeverity, AlertState
from care_api.db.models import Alert, AlertEvent, Notification, Patient, Rule, RuleVersion
from care_api.schemas.events import NotificationRead
from care_api.services import alerts as alerts_service
from care_api.services.audit import record_audit_event
from care_api.services.errors import NotFoundError
from care_api.services.fact_snapshot import active_patient_ids
from notifier.channels import DEFAULT_CHANNELS, DeliveryChannel
from notifier.daily_summary import (
    CATEGORIES as DAILY_SUMMARY_CATEGORIES,
)
from notifier.daily_summary import (
    build_daily_summary_sections,
    gather_daily_summary_facts,
    render_daily_summary_body,
)
from notifier.escalation import EscalationAction, EscalationDecision, decide_escalation
from notifier.routing import resolve_caregiver_for_daily_summary, resolve_recipient
from notifier.templates import render_alert_body

# AlertEvent kinds that count as one pathway stage having been *attempted* —
# whether or not anyone was actually reachable. A skipped stage (no consented
# recipient) still has to count, or a patient with no registered caregiver
# would stall on "caregiver" forever instead of reaching "treating_doctor".
_ATTEMPTED_STAGE_KINDS = ("notified", "notify_skipped_no_consent")


@dataclass(frozen=True)
class DispatchOutcome:
    decision: EscalationDecision
    notification: NotificationRead | None


def dispatch_alert(
    session: Session,
    *,
    alert: Alert,
    pathway: Sequence[str],
    rule_id: str,
    severity: AlertSeverity,
    sla_minutes: int,
    patient_name: str,
    now: datetime.datetime,
    channels: Mapping[str, DeliveryChannel] = DEFAULT_CHANNELS,
) -> DispatchOutcome:
    attempted = _count_attempted_stages(session, alert.id)
    decision = decide_escalation(
        state=alert.state,
        pathway=pathway,
        notified_stages=attempted,
        sla_due_at=alert.sla_due_at,
        now=now,
    )

    if decision.action is EscalationAction.EXHAUSTED:
        alerts_service.add_alert_event(
            session,
            alert_id=alert.id,
            kind="escalation_exhausted",
            note=f"pathway exhausted after {attempted} stage(s)",
        )
        return DispatchOutcome(decision=decision, notification=None)

    if decision.action is not EscalationAction.NOTIFY:
        return DispatchOutcome(decision=decision, notification=None)

    assert decision.role is not None  # NOTIFY always names a role
    recipient = resolve_recipient(session, patient_id=alert.patient_id, role=decision.role)
    if recipient is None:
        alerts_service.add_alert_event(
            session,
            alert_id=alert.id,
            kind="notify_skipped_no_consent",
            note=f"role={decision.role}",
        )
        # Nobody was reachable at this stage — don't make the pathway wait out
        # a full SLA window for a message that was never sent.
        alert.sla_due_at = now
        session.flush()
        return DispatchOutcome(decision=decision, notification=None)

    body = render_alert_body(
        rule_id=rule_id,
        severity_value=severity.value,
        patient_name=patient_name,
        role=decision.role,
    )
    channel = channels[recipient.channel]
    receipt = channel.send(to=recipient.to, body=body)

    notification = Notification(
        alert_id=alert.id,
        patient_id=alert.patient_id,
        recipient_caregiver_id=recipient.caregiver_id,
        recipient_user_id=recipient.user_id,
        channel=recipient.channel,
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
        patient_id=alert.patient_id,
        event_type="notification.sent",
        subject_table="notifications",
        subject_id=notification.id,
        after=NotificationRead.model_validate(notification).model_dump(mode="json"),
    )

    alerts_service.add_alert_event(
        session,
        alert_id=alert.id,
        kind="notified",
        actor_caregiver_id=recipient.caregiver_id,
        actor_user_id=recipient.user_id,
        note=f"role={decision.role} channel={recipient.channel}",
    )
    if receipt.delivered:
        alerts_service.add_alert_event(
            session,
            alert_id=alert.id,
            kind="delivered",
            actor_caregiver_id=recipient.caregiver_id,
            actor_user_id=recipient.user_id,
            note=f"role={decision.role}",
        )

    # Re-arm the acknowledgement window for this newly-notified stage.
    alert.sla_due_at = now + datetime.timedelta(minutes=sla_minutes)
    session.flush()

    return DispatchOutcome(
        decision=decision, notification=NotificationRead.model_validate(notification)
    )


def acknowledge_notification(
    session: Session,
    *,
    notification_id: uuid.UUID,
    now: datetime.datetime,
    actor_user_id: uuid.UUID | None = None,
    actor_caregiver_id: uuid.UUID | None = None,
) -> NotificationRead:
    """Acknowledging the message also acknowledges the alert (first ack
    wins) if it is still open — a caregiver replying to an SMS or a
    clinician clicking "seen" on the dashboard are the same event."""
    notification = session.get(Notification, notification_id)
    if notification is None:
        raise NotFoundError(f"notification {notification_id} not found")

    before = NotificationRead.model_validate(notification).model_dump(mode="json")
    notification.acknowledged_at = now
    session.flush()
    record_audit_event(
        session,
        actor_kind="user" if actor_user_id else "caregiver",
        actor_id=actor_user_id or actor_caregiver_id,
        patient_id=notification.patient_id,
        event_type="notification.acknowledged",
        subject_table="notifications",
        subject_id=notification.id,
        before=before,
        after=NotificationRead.model_validate(notification).model_dump(mode="json"),
    )

    if notification.alert_id is not None:
        alert = session.get(Alert, notification.alert_id)
        if alert is not None and alert.state is AlertState.OPEN:
            alerts_service.acknowledge_alert(
                session,
                alert_id=alert.id,
                now=now,
                actor_user_id=actor_user_id,
                actor_caregiver_id=actor_caregiver_id,
            )
    return NotificationRead.model_validate(notification)


def run_escalation_sweep(
    session: Session,
    *,
    now: datetime.datetime,
    channels: Mapping[str, DeliveryChannel] = DEFAULT_CHANNELS,
) -> tuple[DispatchOutcome, ...]:
    """Every open alert whose current SLA window has expired, escalated (or
    exhausted) one stage. Call this on a recurring cadence — see the module
    docstring for why that cadence isn't Temporal yet."""
    rows = session.execute(
        select(Alert, RuleVersion, Rule.key, Patient.full_name)
        .join(RuleVersion, RuleVersion.id == Alert.rule_version_id)
        .join(Rule, Rule.id == RuleVersion.rule_id)
        .join(Patient, Patient.id == Alert.patient_id)
        .where(Alert.state == AlertState.OPEN, Alert.sla_due_at <= now)
    ).all()

    outcomes = []
    for alert, rule_version, rule_key, patient_name in rows:
        outcomes.append(
            dispatch_alert(
                session,
                alert=alert,
                pathway=tuple(rule_version.pathway),
                rule_id=rule_key,
                severity=alert.severity,
                sla_minutes=rule_version.sla_minutes,
                patient_name=patient_name,
                now=now,
                channels=channels,
            )
        )
    return tuple(outcomes)


def dispatch_daily_summary(
    session: Session,
    *,
    patient_id: uuid.UUID,
    patient_name: str,
    day: datetime.date,
    now: datetime.datetime,
    channels: Mapping[str, DeliveryChannel] = DEFAULT_CHANNELS,
) -> NotificationRead | None:
    """PR-01: the caregiver daily summary. No escalation/SLA state machine
    (unlike ``dispatch_alert``) — one best-effort send. ``None`` (no
    consented caregiver, or one authorised for none of the daily-summary
    categories) is a real, expected outcome, never an error."""
    recipient = resolve_caregiver_for_daily_summary(
        session, patient_id, categories=DAILY_SUMMARY_CATEGORIES
    )
    if recipient is None:
        return None

    facts = gather_daily_summary_facts(session, patient_id, day, now=now)
    sections = build_daily_summary_sections(facts, recipient.authorised_categories)
    body = render_daily_summary_body(patient_name=patient_name, sections=sections)

    channel = channels["sms"]
    receipt = channel.send(to=recipient.phone_e164, body=body)

    notification = Notification(
        alert_id=None,
        patient_id=patient_id,
        recipient_caregiver_id=recipient.caregiver_id,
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
        event_type="notification.daily_summary_sent",
        subject_table="notifications",
        subject_id=notification.id,
        after=NotificationRead.model_validate(notification).model_dump(mode="json"),
    )
    return NotificationRead.model_validate(notification)


def dispatch_daily_summaries_for_all_active(
    session: Session,
    day: datetime.date,
    *,
    now: datetime.datetime,
    channels: Mapping[str, DeliveryChannel] = DEFAULT_CHANNELS,
) -> int:
    """Called once nightly, for "yesterday", by
    ``scheduler.activities.SchedulerActivities.dispatch_daily_caregiver_summaries``.
    Returns the number of caregivers actually sent to."""
    sent = 0
    for patient_id in active_patient_ids(session):
        patient = session.get(Patient, patient_id)
        if patient is None:
            continue
        outcome = dispatch_daily_summary(
            session,
            patient_id=patient_id,
            patient_name=patient.full_name,
            day=day,
            now=now,
            channels=channels,
        )
        if outcome is not None:
            sent += 1
    return sent


def _count_attempted_stages(session: Session, alert_id: uuid.UUID) -> int:
    return len(
        session.execute(
            select(AlertEvent.id).where(
                AlertEvent.alert_id == alert_id, AlertEvent.kind.in_(_ATTEMPTED_STAGE_KINDS)
            )
        )
        .scalars()
        .all()
    )
