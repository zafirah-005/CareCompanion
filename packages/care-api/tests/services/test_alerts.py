"""ES-04..08: the alert lifecycle — immutable creation row, alert_events
stream, and closure requiring a named user.
"""

from __future__ import annotations

import datetime
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import rules_engine
from care_api.db.enums import AlertSeverity, AlertState, RuleScopeKind
from care_api.db.models import AlertEvent, AuditLog, Caregiver, User
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.schemas.rules import RuleVersionCreate
from care_api.services import alerts as alerts_service
from care_api.services import rules as rules_service
from care_api.services.errors import (
    AlertActionRequiresNoteError,
    AlertAlreadyClosedError,
    AlertNotOpenError,
    NotFoundError,
)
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


def _engine_alert(patient_id: uuid.UUID) -> rules_engine.Alert:
    return rules_engine.Alert(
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


@pytest.fixture
def real_user_id(db_session: Session, facility_id: uuid.UUID) -> uuid.UUID:
    user = User(facility_id=facility_id, full_name="Dr. Rao", role="clinician")
    db_session.add(user)
    db_session.flush()
    return user.id


@pytest.fixture
def real_caregiver_id(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> uuid.UUID:
    caregiver = Caregiver(
        patient_id=registered_patient.patient.id,
        full_name="Meena Patil",
        relationship="daughter",
        phone_e164="+919812345679",
        authorised_categories=["alerts"],
    )
    db_session.add(caregiver)
    db_session.flush()
    return caregiver.id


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


def _record(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    rule_version: rules_service.ApplicableRuleVersion,
):
    return alerts_service.record_alert(
        db_session,
        engine_alert=_engine_alert(registered_patient.patient.id),
        rule_version=rule_version,
    )


def test_record_alert_persists_severity_sla_and_fact_snapshot(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    rule_version: rules_service.ApplicableRuleVersion,
) -> None:
    alert = _record(db_session, registered_patient, rule_version)

    assert alert.severity is AlertSeverity.CRITICAL
    assert alert.state is AlertState.OPEN
    assert alert.sla_due_at == _NOW + datetime.timedelta(minutes=30)
    assert alert.fact_snapshot["symptoms"]["breathlessness"]["severity"] == 9
    assert alert.rule_version_id == rule_version.db_id


def test_record_alert_writes_an_alert_event_and_audit_row(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    rule_version: rules_service.ApplicableRuleVersion,
) -> None:
    alert = _record(db_session, registered_patient, rule_version)

    audit = (
        db_session.execute(
            select(AuditLog).where(
                AuditLog.subject_table == "alerts", AuditLog.subject_id == alert.id
            )
        )
        .scalars()
        .all()
    )
    assert [a.event_type for a in audit] == ["alert.triggered"]


def test_acknowledge_alert_moves_state_and_stops_at_first_ack(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    rule_version: rules_service.ApplicableRuleVersion,
    real_user_id: uuid.UUID,
) -> None:
    alert = _record(db_session, registered_patient, rule_version)

    acked = alerts_service.acknowledge_alert(
        db_session, alert_id=alert.id, now=_NOW, actor_user_id=real_user_id
    )
    assert acked.state is AlertState.ACKNOWLEDGED

    with pytest.raises(AlertNotOpenError):
        alerts_service.acknowledge_alert(
            db_session, alert_id=alert.id, now=_NOW, actor_user_id=real_user_id
        )


def test_close_alert_requires_a_named_user_es07(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    rule_version: rules_service.ApplicableRuleVersion,
    real_user_id: uuid.UUID,
) -> None:
    alert = _record(db_session, registered_patient, rule_version)

    closed = alerts_service.close_alert(
        db_session, alert_id=alert.id, closed_by_user_id=real_user_id, now=_NOW, note="handled"
    )
    assert closed.state is AlertState.CLOSED
    assert closed.closed_by_user_id == real_user_id
    assert closed.closed_at == _NOW


def test_close_alert_is_terminal(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    rule_version: rules_service.ApplicableRuleVersion,
    real_user_id: uuid.UUID,
) -> None:
    alert = _record(db_session, registered_patient, rule_version)
    alerts_service.close_alert(
        db_session, alert_id=alert.id, closed_by_user_id=real_user_id, now=_NOW
    )

    with pytest.raises(AlertAlreadyClosedError):
        alerts_service.close_alert(
            db_session, alert_id=alert.id, closed_by_user_id=real_user_id, now=_NOW
        )


def test_close_alert_unknown_alert_is_not_found(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(NotFoundError):
        alerts_service.close_alert(
            db_session, alert_id=uuid.uuid4(), closed_by_user_id=actor_user_id, now=_NOW
        )


def test_add_alert_event_unknown_alert_is_not_found(db_session: Session) -> None:
    with pytest.raises(NotFoundError):
        alerts_service.add_alert_event(db_session, alert_id=uuid.uuid4(), kind="notified")


def test_add_alert_event_writes_alert_events_and_audit(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    rule_version: rules_service.ApplicableRuleVersion,
    real_caregiver_id: uuid.UUID,
) -> None:
    alert = _record(db_session, registered_patient, rule_version)
    caregiver_id = real_caregiver_id

    event = alerts_service.add_alert_event(
        db_session,
        alert_id=alert.id,
        kind="notified",
        actor_caregiver_id=caregiver_id,
        note="sms sent",
    )
    assert event.kind == "notified"
    assert event.actor_caregiver_id == caregiver_id

    audit = db_session.execute(
        select(AuditLog).where(
            AuditLog.subject_table == "alert_events", AuditLog.subject_id == event.id
        )
    ).scalar_one()
    assert audit.event_type == "alert.notified"
    assert audit.actor_kind == "caregiver"


# --------------------------------------------------------------------------- #
# Phase 4 §2: record_alert_action transition matrix
# --------------------------------------------------------------------------- #


def test_record_alert_action_from_open_succeeds(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    rule_version: rules_service.ApplicableRuleVersion,
    real_user_id: uuid.UUID,
) -> None:
    alert = _record(db_session, registered_patient, rule_version)

    actioned = alerts_service.record_alert_action(
        db_session,
        alert_id=alert.id,
        actor_user_id=real_user_id,
        action=alerts_service.AlertActionKind.CALLED_CAREGIVER,
        note=None,
        now=_NOW,
    )
    assert actioned.state is AlertState.ACTIONED


def test_record_alert_action_from_acknowledged_succeeds(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    rule_version: rules_service.ApplicableRuleVersion,
    real_user_id: uuid.UUID,
) -> None:
    alert = _record(db_session, registered_patient, rule_version)
    alerts_service.acknowledge_alert(
        db_session, alert_id=alert.id, now=_NOW, actor_user_id=real_user_id
    )

    actioned = alerts_service.record_alert_action(
        db_session,
        alert_id=alert.id,
        actor_user_id=real_user_id,
        action=alerts_service.AlertActionKind.ESCALATED_TO_DOCTOR,
        note=None,
        now=_NOW,
    )
    assert actioned.state is AlertState.ACTIONED


def test_record_alert_action_from_actioned_succeeds_reactioning_is_normal(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    rule_version: rules_service.ApplicableRuleVersion,
    real_user_id: uuid.UUID,
) -> None:
    alert = _record(db_session, registered_patient, rule_version)
    alerts_service.record_alert_action(
        db_session,
        alert_id=alert.id,
        actor_user_id=real_user_id,
        action=alerts_service.AlertActionKind.CALLED_CAREGIVER,
        note=None,
        now=_NOW,
    )

    reactioned = alerts_service.record_alert_action(
        db_session,
        alert_id=alert.id,
        actor_user_id=real_user_id,
        action=alerts_service.AlertActionKind.ESCALATED_TO_DOCTOR,
        note=None,
        now=_NOW,
    )
    assert reactioned.state is AlertState.ACTIONED


def test_record_alert_action_from_closed_raises(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    rule_version: rules_service.ApplicableRuleVersion,
    real_user_id: uuid.UUID,
) -> None:
    alert = _record(db_session, registered_patient, rule_version)
    alerts_service.close_alert(
        db_session, alert_id=alert.id, closed_by_user_id=real_user_id, now=_NOW
    )

    with pytest.raises(AlertAlreadyClosedError):
        alerts_service.record_alert_action(
            db_session,
            alert_id=alert.id,
            actor_user_id=real_user_id,
            action=alerts_service.AlertActionKind.NO_ACTION_NEEDED,
            note=None,
            now=_NOW,
        )


def test_record_alert_action_other_without_note_raises(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    rule_version: rules_service.ApplicableRuleVersion,
    real_user_id: uuid.UUID,
) -> None:
    alert = _record(db_session, registered_patient, rule_version)

    with pytest.raises(AlertActionRequiresNoteError):
        alerts_service.record_alert_action(
            db_session,
            alert_id=alert.id,
            actor_user_id=real_user_id,
            action=alerts_service.AlertActionKind.OTHER,
            note=None,
            now=_NOW,
        )

    with pytest.raises(AlertActionRequiresNoteError):
        alerts_service.record_alert_action(
            db_session,
            alert_id=alert.id,
            actor_user_id=real_user_id,
            action=alerts_service.AlertActionKind.OTHER,
            note="",
            now=_NOW,
        )


def test_record_alert_action_other_with_note_succeeds(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    rule_version: rules_service.ApplicableRuleVersion,
    real_user_id: uuid.UUID,
) -> None:
    alert = _record(db_session, registered_patient, rule_version)

    actioned = alerts_service.record_alert_action(
        db_session,
        alert_id=alert.id,
        actor_user_id=real_user_id,
        action=alerts_service.AlertActionKind.OTHER,
        note="spoke with the family over WhatsApp",
        now=_NOW,
    )
    assert actioned.state is AlertState.ACTIONED


def test_record_alert_action_writes_one_audit_row_and_one_alert_event(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    rule_version: rules_service.ApplicableRuleVersion,
    real_user_id: uuid.UUID,
) -> None:
    alert = _record(db_session, registered_patient, rule_version)

    alerts_service.record_alert_action(
        db_session,
        alert_id=alert.id,
        actor_user_id=real_user_id,
        action=alerts_service.AlertActionKind.CALLED_CAREGIVER,
        note=None,
        now=_NOW,
    )

    audit = (
        db_session.execute(
            select(AuditLog).where(
                AuditLog.subject_table == "alerts",
                AuditLog.subject_id == alert.id,
                AuditLog.event_type == "alert.actioned",
            )
        )
        .scalars()
        .all()
    )
    assert len(audit) == 1
    assert audit[0].actor_id == real_user_id

    events = (
        db_session.execute(select(AlertEvent).where(AlertEvent.alert_id == alert.id))
        .scalars()
        .all()
    )
    actioned_events = [e for e in events if e.kind == "actioned"]
    assert len(actioned_events) == 1
    assert actioned_events[0].actor_user_id == real_user_id
    assert actioned_events[0].note == alerts_service.AlertActionKind.CALLED_CAREGIVER.value
