"""ES-04..08 x notifier: delivery, acknowledgement, and SLA-driven
re-escalation to the next pathway contact — the DB-backed integration layer
over ``escalation.decide_escalation`` and ``routing.resolve_recipient``.
"""

from __future__ import annotations

import datetime
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import rules_engine
from care_api.db.enums import AlertSeverity, AlertState, RuleScopeKind
from care_api.db.models import Alert, AlertEvent, Notification
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.schemas.rules import RuleVersionCreate
from care_api.services import alerts as alerts_service
from care_api.services import rules as rules_service
from notifier.dispatch import (
    acknowledge_notification,
    dispatch_alert,
    dispatch_daily_summaries_for_all_active,
    dispatch_daily_summary,
    run_escalation_sweep,
)
from notifier.escalation import EscalationAction
from rules_engine.facts import (
    AdherenceFact,
    CaptureState,
    ContactFact,
    FactSnapshot,
    ProgressFact,
    SymptomFact,
    SymptomTrend,
)

_NOW = datetime.datetime(2030, 1, 1, tzinfo=datetime.UTC)


@pytest.fixture
def rule_version(db_session: Session) -> rules_service.ApplicableRuleVersion:
    payload = RuleVersionCreate(
        rule_key="breathlessness-worsening",
        scope_kind=RuleScopeKind.GLOBAL,
        condition={
            "kind": "comparison",
            "fact": "symptoms.breathlessness.severity",
            "op": "gte",
            "value": 8,
        },
        severity=AlertSeverity.CRITICAL,
        sla_minutes=30,
        pathway=["caregiver", "treating_doctor"],
        hot=True,
        emergency_content_key="emergency.chest_pain",
    )
    return rules_service.create_rule_version(db_session, payload, actor_user_id=None)


@pytest.fixture
def open_alert(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    rule_version: rules_service.ApplicableRuleVersion,
) -> Alert:
    patient_id = registered_patient.patient.id
    engine_alert = rules_engine.Alert(
        rule_id="breathlessness-worsening",
        rule_version=1,
        patient_id=patient_id,
        severity=rules_engine.AlertSeverity.CRITICAL,
        triggered_at=_NOW,
        sla_due_at=_NOW + datetime.timedelta(minutes=30),
        pathway=("caregiver", "treating_doctor"),
        hot=True,
        fact_snapshot=FactSnapshot(
            patient_id=patient_id,
            cohort_ids=frozenset(),
            as_of=_NOW,
            symptoms={
                "breathlessness": SymptomFact(CaptureState.VALUE, 9, SymptomTrend.UNKNOWN, 0)
            },
            adherence=AdherenceFact(0, 0, 0),
            contact=ContactFact(0),
            progress=ProgressFact(None, None, None),
        ),
    )
    alert_read = alerts_service.record_alert(
        db_session, engine_alert=engine_alert, rule_version=rule_version
    )
    alert = db_session.get(Alert, alert_read.id)
    assert alert is not None
    return alert


def _dispatch(db_session: Session, alert: Alert, *, now: datetime.datetime = _NOW):
    return dispatch_alert(
        db_session,
        alert=alert,
        pathway=("caregiver", "treating_doctor"),
        rule_id="breathlessness-worsening",
        severity=AlertSeverity.CRITICAL,
        sla_minutes=30,
        patient_name="Asha Patil",
        now=now,
    )


def test_dispatch_notifies_the_first_stage_and_creates_a_notification(
    db_session: Session, open_alert: Alert, consented_caregiver_id: uuid.UUID
) -> None:
    outcome = _dispatch(db_session, open_alert)

    assert outcome.decision.action is EscalationAction.NOTIFY
    assert outcome.notification is not None
    assert outcome.notification.recipient_caregiver_id == consented_caregiver_id
    assert outcome.notification.channel == "sms"
    assert outcome.notification.delivered_at is not None

    events = (
        db_session.execute(select(AlertEvent.kind).where(AlertEvent.alert_id == open_alert.id))
        .scalars()
        .all()
    )
    assert "notified" in events
    assert "delivered" in events


def test_dispatch_re_arms_the_sla_window_for_the_notified_stage(
    db_session: Session, open_alert: Alert, consented_caregiver_id: uuid.UUID
) -> None:
    _dispatch(db_session, open_alert)
    assert open_alert.sla_due_at == _NOW + datetime.timedelta(minutes=30)


def test_dispatch_skips_a_role_with_no_consented_recipient_and_expires_the_wait(
    db_session: Session, open_alert: Alert
) -> None:
    # No caregiver registered at all — nothing to notify at stage 0.
    outcome = _dispatch(db_session, open_alert)

    assert outcome.decision.action is EscalationAction.NOTIFY
    assert outcome.notification is None
    assert open_alert.sla_due_at == _NOW  # don't wait out a full SLA for nobody

    events = (
        db_session.execute(select(AlertEvent.kind).where(AlertEvent.alert_id == open_alert.id))
        .scalars()
        .all()
    )
    assert events == ["triggered", "notify_skipped_no_consent"]


def test_sweep_escalates_to_the_next_stage_once_sla_expires(
    db_session: Session,
    open_alert: Alert,
    consented_caregiver_id: uuid.UUID,
    treating_doctor_id: uuid.UUID,
) -> None:
    first = _dispatch(db_session, open_alert)
    assert first.notification is not None
    later = open_alert.sla_due_at + datetime.timedelta(seconds=1)

    outcomes = run_escalation_sweep(db_session, now=later)

    assert len(outcomes) == 1
    outcome = outcomes[0]
    assert outcome.decision.action is EscalationAction.NOTIFY
    assert outcome.decision.role == "treating_doctor"
    assert outcome.notification is not None
    assert outcome.notification.recipient_user_id == treating_doctor_id
    assert outcome.notification.channel == "dashboard"


def test_sweep_ignores_alerts_not_yet_due(
    db_session: Session, open_alert: Alert, consented_caregiver_id: uuid.UUID
) -> None:
    _dispatch(db_session, open_alert)
    outcomes = run_escalation_sweep(db_session, now=_NOW + datetime.timedelta(minutes=1))
    assert outcomes == ()


def test_sweep_marks_exhausted_once_the_pathway_runs_out(
    db_session: Session, open_alert: Alert, consented_caregiver_id: uuid.UUID
) -> None:
    _dispatch(db_session, open_alert)

    # No treating doctor assigned -> stage 1 (treating_doctor) is skipped, not
    # notified — but it still counts as attempted, so sla_due_at is set to
    # "now" (don't wait a full SLA window for nobody).
    second = run_escalation_sweep(db_session, now=open_alert.sla_due_at)
    assert len(second) == 1
    assert second[0].decision.role == "treating_doctor"
    assert second[0].notification is None

    # Both pathway stages have now been attempted -> exhausted.
    third = run_escalation_sweep(db_session, now=open_alert.sla_due_at)
    assert len(third) == 1
    assert third[0].decision.action is EscalationAction.EXHAUSTED

    events = (
        db_session.execute(select(AlertEvent.kind).where(AlertEvent.alert_id == open_alert.id))
        .scalars()
        .all()
    )
    assert "escalation_exhausted" in events


def test_sweep_ignores_alerts_that_are_no_longer_open(
    db_session: Session,
    open_alert: Alert,
    consented_caregiver_id: uuid.UUID,
    real_user_id: uuid.UUID,
) -> None:
    _dispatch(db_session, open_alert)
    alerts_service.acknowledge_alert(
        db_session, alert_id=open_alert.id, now=_NOW, actor_user_id=real_user_id
    )
    outcomes = run_escalation_sweep(db_session, now=open_alert.sla_due_at)
    assert outcomes == ()


def test_acknowledge_notification_also_acknowledges_the_open_alert(
    db_session: Session, open_alert: Alert, consented_caregiver_id: uuid.UUID
) -> None:
    outcome = _dispatch(db_session, open_alert)
    assert outcome.notification is not None

    acked = acknowledge_notification(
        db_session,
        notification_id=outcome.notification.id,
        now=_NOW,
        actor_caregiver_id=consented_caregiver_id,
    )
    assert acked.acknowledged_at == _NOW

    refreshed = db_session.get(Alert, open_alert.id)
    assert refreshed is not None
    assert refreshed.state is AlertState.ACKNOWLEDGED


def test_acknowledge_notification_unknown_id_is_not_found(db_session: Session) -> None:
    from care_api.services.errors import NotFoundError

    with pytest.raises(NotFoundError):
        acknowledge_notification(db_session, notification_id=uuid.uuid4(), now=_NOW)


def test_acknowledge_notification_after_alert_already_closed_does_not_reopen_it(
    db_session: Session,
    open_alert: Alert,
    consented_caregiver_id: uuid.UUID,
    real_user_id: uuid.UUID,
) -> None:
    outcome = _dispatch(db_session, open_alert)
    assert outcome.notification is not None
    alerts_service.close_alert(
        db_session, alert_id=open_alert.id, closed_by_user_id=real_user_id, now=_NOW
    )

    acknowledge_notification(
        db_session,
        notification_id=outcome.notification.id,
        now=_NOW,
        actor_caregiver_id=consented_caregiver_id,
    )

    refreshed = db_session.get(Alert, open_alert.id)
    assert refreshed is not None
    assert refreshed.state is AlertState.CLOSED


def test_dispatch_waits_when_called_again_before_the_sla_expires(
    db_session: Session, open_alert: Alert, consented_caregiver_id: uuid.UUID
) -> None:
    _dispatch(db_session, open_alert)
    outcome = _dispatch(db_session, open_alert, now=_NOW + datetime.timedelta(minutes=1))
    assert outcome.decision.action is EscalationAction.WAIT
    assert outcome.notification is None


def test_dispatch_is_settled_once_the_alert_is_no_longer_open(
    db_session: Session,
    open_alert: Alert,
    consented_caregiver_id: uuid.UUID,
    real_user_id: uuid.UUID,
) -> None:
    _dispatch(db_session, open_alert)
    alerts_service.acknowledge_alert(
        db_session, alert_id=open_alert.id, now=_NOW, actor_user_id=real_user_id
    )
    outcome = _dispatch(db_session, open_alert)
    assert outcome.decision.action is EscalationAction.SETTLED
    assert outcome.notification is None


def test_dispatch_records_notified_without_delivered_when_the_channel_fails(
    db_session: Session, open_alert: Alert, consented_caregiver_id: uuid.UUID
) -> None:
    from notifier.channels import DeliveryReceipt

    class _FailingSmsChannel:
        name = "sms"

        def send(self, *, to: str, body: str) -> DeliveryReceipt:
            del to, body
            return DeliveryReceipt(delivered=False)

    outcome = dispatch_alert(
        db_session,
        alert=open_alert,
        pathway=("caregiver", "treating_doctor"),
        rule_id="breathlessness-worsening",
        severity=AlertSeverity.CRITICAL,
        sla_minutes=30,
        patient_name="Asha Patil",
        now=_NOW,
        channels={"sms": _FailingSmsChannel(), "dashboard": _FailingSmsChannel()},
    )

    assert outcome.notification is not None
    assert outcome.notification.delivered_at is None
    events = (
        db_session.execute(select(AlertEvent.kind).where(AlertEvent.alert_id == open_alert.id))
        .scalars()
        .all()
    )
    assert "notified" in events
    assert "delivered" not in events


def test_notification_row_has_no_alert_id_is_acknowledged_without_touching_any_alert(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    standalone = Notification(
        patient_id=registered_patient.patient.id,
        channel="sms",
        body="reminder",
        sent_at=_NOW,
    )
    db_session.add(standalone)
    db_session.flush()

    acked = acknowledge_notification(
        db_session, notification_id=standalone.id, now=_NOW, actor_user_id=uuid.uuid4()
    )
    assert acked.acknowledged_at == _NOW


def _authorise_caregiver(
    db_session: Session, patient_id: uuid.UUID, *, categories: list[str]
) -> uuid.UUID:
    from care_api.db.enums import ConsentPurpose, ConsentState
    from care_api.db.models import Caregiver, Consent

    db_session.add(
        Consent(
            patient_id=patient_id,
            purpose=ConsentPurpose.CAREGIVER_DISCLOSURE,
            state=ConsentState.GRANTED,
            notice_version="dpdp-v1",
            notice_language="mr",
        )
    )
    caregiver = Caregiver(
        patient_id=patient_id,
        full_name="Meena Patil",
        relationship="daughter",
        phone_e164="+919812345679",
        authorised_categories=categories,
        is_primary=True,
    )
    db_session.add(caregiver)
    db_session.flush()
    return caregiver.id


def test_dispatch_daily_summary_sends_only_authorised_sections(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    from care_api.db.enums import DoseState
    from care_api.db.models import DoseEvent, Medication, MedicationSchedule

    patient_id = registered_patient.patient.id
    day = datetime.date(2026, 9, 10)
    caregiver_id = _authorise_caregiver(db_session, patient_id, categories=["medication"])

    medication = Medication(programme_id=registered_patient.programme.id, name="Metformin")
    db_session.add(medication)
    db_session.flush()
    schedule = MedicationSchedule(
        medication_id=medication.id,
        quantity="1 tablet",
        times_of_day=[datetime.time(8, 0)],
        effective_from=day,
    )
    db_session.add(schedule)
    db_session.flush()
    db_session.add(
        DoseEvent(
            patient_id=patient_id,
            schedule_id=schedule.id,
            scheduled_for=datetime.datetime(2026, 9, 10, 8, tzinfo=datetime.UTC),
            state=DoseState.TAKEN,
        )
    )
    db_session.flush()

    result = dispatch_daily_summary(
        db_session,
        patient_id=patient_id,
        patient_name=registered_patient.patient.full_name,
        day=day,
        now=_NOW,
    )

    assert result is not None
    assert result.recipient_caregiver_id == caregiver_id
    assert result.channel == "sms"
    assert "Medication: took 1 of 1 doses today." in result.body
    assert result.delivered_at is not None


def test_dispatch_daily_summary_is_none_without_a_consented_caregiver(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    result = dispatch_daily_summary(
        db_session,
        patient_id=registered_patient.patient.id,
        patient_name=registered_patient.patient.full_name,
        day=datetime.date(2026, 9, 10),
        now=_NOW,
    )
    assert result is None


def test_dispatch_daily_summaries_for_all_active_only_counts_actual_sends(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    from care_api.db.enums import ProgrammeStatus
    from care_api.db.models import CareProgramme

    day = datetime.date(2026, 9, 10)
    assert dispatch_daily_summaries_for_all_active(db_session, day, now=_NOW) == 0

    programme = db_session.get(CareProgramme, registered_patient.programme.id)
    assert programme is not None
    programme.status = ProgrammeStatus.ACTIVE
    db_session.flush()
    _authorise_caregiver(db_session, registered_patient.patient.id, categories=["medication"])

    assert dispatch_daily_summaries_for_all_active(db_session, day, now=_NOW) == 1
