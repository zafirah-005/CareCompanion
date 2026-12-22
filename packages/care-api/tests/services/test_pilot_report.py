"""4.4: the pilot instrumentation report — one test per pilot objective, plus
the end-to-end wiring in ``build_pilot_report``.
"""

from __future__ import annotations

import datetime
import random
import uuid

import pytest
from sqlalchemy.orm import Session

from care_api.db.enums import (
    AlertSeverity,
    CallDirection,
    CallDisposition,
    ConsentPurpose,
    ConsentState,
    DoseState,
    RuleScopeKind,
)
from care_api.db.models import (
    Alert,
    AlertEvent,
    AuditLog,
    CallAttempt,
    Caregiver,
    Consent,
    DoseEvent,
    Medication,
    MedicationSchedule,
    Patient,
)
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.schemas.rules import RuleVersionCreate
from care_api.services.pilot_report import build_pilot_report
from care_api.services.rules import create_rule_version

_START = datetime.datetime(2026, 9, 1, tzinfo=datetime.UTC)
_END = datetime.datetime(2026, 9, 6, tzinfo=datetime.UTC)


def _call_attempt(
    db_session: Session,
    *,
    patient_id: uuid.UUID,
    programme_id: uuid.UUID,
    disposition: CallDisposition | None,
    created_at: datetime.datetime,
) -> CallAttempt:
    call = CallAttempt(
        patient_id=patient_id,
        programme_id=programme_id,
        direction=CallDirection.OUTBOUND,
        purpose="morning_checkin",
        disposition=disposition,
        created_at=created_at,
    )
    db_session.add(call)
    db_session.flush()
    return call


@pytest.fixture
def rule_version_id(db_session: Session, actor_user_id: uuid.UUID) -> uuid.UUID:
    applicable = create_rule_version(
        db_session,
        RuleVersionCreate(
            rule_key="breathlessness-worsening",
            scope_kind=RuleScopeKind.GLOBAL,
            condition={
                "kind": "comparison",
                "fact": "symptoms.breathlessness.trend",
                "op": "eq",
                "value": "worsened",
            },
            severity=AlertSeverity.HIGH,
            sla_minutes=30,
            pathway=["caregiver"],
        ),
        actor_user_id=actor_user_id,
    )
    return applicable.db_id


def _alert(
    db_session: Session,
    *,
    patient_id: uuid.UUID,
    rule_version_id: uuid.UUID,
    severity: AlertSeverity,
    created_at: datetime.datetime,
) -> Alert:
    alert = Alert(
        patient_id=patient_id,
        rule_version_id=rule_version_id,
        severity=severity,
        fact_snapshot={},
        sla_due_at=created_at + datetime.timedelta(minutes=30),
        created_at=created_at,
    )
    db_session.add(alert)
    db_session.flush()
    return alert


def test_call_completion_counts_only_settled_attempts(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    patient_id = registered_patient.patient.id
    programme_id = registered_patient.programme.id
    _call_attempt(
        db_session,
        patient_id=patient_id,
        programme_id=programme_id,
        disposition=CallDisposition.COMPLETED,
        created_at=_START + datetime.timedelta(days=1),
    )
    _call_attempt(
        db_session,
        patient_id=patient_id,
        programme_id=programme_id,
        disposition=CallDisposition.NO_ANSWER,
        created_at=_START + datetime.timedelta(days=2),
    )
    # Not yet resolved — must be excluded from both numerator and denominator.
    _call_attempt(
        db_session,
        patient_id=patient_id,
        programme_id=programme_id,
        disposition=None,
        created_at=_START + datetime.timedelta(days=3),
    )

    report = build_pilot_report(db_session, start=_START, end=_END)

    assert report.call_completion.attempted == 2
    assert report.call_completion.completed == 1
    assert report.call_completion.completion_rate == pytest.approx(0.5)
    assert report.cohort_patient_count == 1


def test_dose_adherence_sums_scheduled_and_taken(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    patient_id = registered_patient.patient.id
    programme_id = registered_patient.programme.id
    _call_attempt(
        db_session,
        patient_id=patient_id,
        programme_id=programme_id,
        disposition=CallDisposition.COMPLETED,
        created_at=_START + datetime.timedelta(days=1),
    )
    medication = Medication(programme_id=programme_id, name="Metformin")
    db_session.add(medication)
    db_session.flush()
    schedule = MedicationSchedule(
        medication_id=medication.id,
        quantity="1 tablet",
        times_of_day=[datetime.time(8, 0)],
        effective_from=datetime.date(2026, 9, 1),
    )
    db_session.add(schedule)
    db_session.flush()
    db_session.add(
        DoseEvent(
            patient_id=patient_id,
            schedule_id=schedule.id,
            scheduled_for=_START + datetime.timedelta(days=1, hours=8),
            state=DoseState.TAKEN,
        )
    )
    db_session.add(
        DoseEvent(
            patient_id=patient_id,
            schedule_id=schedule.id,
            scheduled_for=_START + datetime.timedelta(days=2, hours=8),
            state=DoseState.MISSED,
        )
    )
    db_session.flush()

    report = build_pilot_report(db_session, start=_START, end=_END)

    assert report.dose_adherence.scheduled == 2
    assert report.dose_adherence.taken == 1
    assert report.dose_adherence.adherence_ratio == pytest.approx(0.5)


def test_alert_notification_latency_per_severity_tier(
    db_session: Session, registered_patient: PatientOnboardingResult, rule_version_id: uuid.UUID
) -> None:
    patient_id = registered_patient.patient.id
    programme_id = registered_patient.programme.id
    _call_attempt(
        db_session,
        patient_id=patient_id,
        programme_id=programme_id,
        disposition=CallDisposition.COMPLETED,
        created_at=_START,
    )
    created_at = _START + datetime.timedelta(days=1)
    alert = _alert(
        db_session,
        patient_id=patient_id,
        rule_version_id=rule_version_id,
        severity=AlertSeverity.HIGH,
        created_at=created_at,
    )
    db_session.add(
        AlertEvent(
            alert_id=alert.id,
            kind="notified",
            occurred_at=created_at + datetime.timedelta(minutes=12),
        )
    )
    # A second, never-notified HIGH alert — must count toward alert_count but
    # not toward notified_count or the latency statistics.
    _alert(
        db_session,
        patient_id=patient_id,
        rule_version_id=rule_version_id,
        severity=AlertSeverity.HIGH,
        created_at=created_at,
    )
    db_session.flush()

    report = build_pilot_report(db_session, start=_START, end=_END)

    high = next(r for r in report.alert_notification_latency if r.severity == AlertSeverity.HIGH)
    assert high.alert_count == 2
    assert high.notified_count == 1
    assert high.mean_minutes == pytest.approx(12)
    critical = next(
        r for r in report.alert_notification_latency if r.severity == AlertSeverity.CRITICAL
    )
    assert critical.alert_count == 0
    assert critical.mean_minutes is None


def test_manual_dashboard_writes_counts_user_actor_kind_only(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    patient_id = registered_patient.patient.id
    programme_id = registered_patient.programme.id
    _call_attempt(
        db_session,
        patient_id=patient_id,
        programme_id=programme_id,
        disposition=CallDisposition.COMPLETED,
        created_at=_START,
    )
    db_session.add(
        AuditLog(
            occurred_at=_START + datetime.timedelta(hours=1),
            actor_kind="user",
            actor_id=actor_user_id,
            patient_id=patient_id,
            event_type="alert.closed",
            subject_table="alerts",
            subject_id=uuid.uuid4(),
        )
    )
    db_session.add(
        AuditLog(
            occurred_at=_START + datetime.timedelta(hours=2),
            actor_kind="system",
            actor_id=None,
            patient_id=patient_id,
            event_type="alert.triggered",
            subject_table="alerts",
            subject_id=uuid.uuid4(),
        )
    )
    db_session.flush()

    report = build_pilot_report(db_session, start=_START, end=_END)

    assert report.manual_dashboard_writes.total == 1
    assert report.manual_dashboard_writes.by_event_type == {"alert.closed": 1}


def test_caregiver_summary_coverage_requires_consent_and_authorised_category(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    patient_id = registered_patient.patient.id
    programme_id = registered_patient.programme.id
    _call_attempt(
        db_session,
        patient_id=patient_id,
        programme_id=programme_id,
        disposition=CallDisposition.COMPLETED,
        created_at=_START,
    )
    db_session.add(
        Consent(
            patient_id=patient_id,
            purpose=ConsentPurpose.CAREGIVER_DISCLOSURE,
            state=ConsentState.GRANTED,
            granted_at=_START,
            notice_version="v1",
            notice_language="en",
        )
    )
    db_session.add(
        Caregiver(
            patient_id=patient_id,
            full_name="Meena Patil",
            relationship="daughter",
            phone_e164="+919812345679",
            authorised_categories=["medication"],
        )
    )
    db_session.flush()

    report = build_pilot_report(db_session, start=_START, end=_END)

    assert report.caregiver_summary_coverage.total_patients == 1
    assert report.caregiver_summary_coverage.with_active_consented_summary == 1
    assert report.caregiver_summary_coverage.share == pytest.approx(1.0)


def test_caregiver_summary_coverage_excludes_withdrawn_consent(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    patient_id = registered_patient.patient.id
    programme_id = registered_patient.programme.id
    _call_attempt(
        db_session,
        patient_id=patient_id,
        programme_id=programme_id,
        disposition=CallDisposition.COMPLETED,
        created_at=_START,
    )
    db_session.add(
        Consent(
            patient_id=patient_id,
            purpose=ConsentPurpose.CAREGIVER_DISCLOSURE,
            state=ConsentState.WITHDRAWN,
            notice_version="v1",
            notice_language="en",
        )
    )
    db_session.add(
        Caregiver(
            patient_id=patient_id,
            full_name="Meena Patil",
            relationship="daughter",
            phone_e164="+919812345679",
            authorised_categories=["medication"],
        )
    )
    db_session.flush()

    report = build_pilot_report(db_session, start=_START, end=_END)

    assert report.caregiver_summary_coverage.with_active_consented_summary == 0
    assert report.caregiver_summary_coverage.share == pytest.approx(0.0)


def test_reconstruction_checks_sample_size_capped_at_cohort_size(
    db_session: Session, registered_patient: PatientOnboardingResult, facility_id: uuid.UUID
) -> None:
    patient_id = registered_patient.patient.id
    programme_id = registered_patient.programme.id
    _call_attempt(
        db_session,
        patient_id=patient_id,
        programme_id=programme_id,
        disposition=CallDisposition.COMPLETED,
        created_at=_START,
    )
    db_session.add(
        AuditLog(
            occurred_at=_START,
            actor_kind="system",
            actor_id=None,
            patient_id=patient_id,
            event_type="care_programme.activated",
            subject_table="care_programmes",
            subject_id=uuid.uuid4(),
        )
    )
    db_session.flush()

    report = build_pilot_report(db_session, start=_START, end=_END, rng=random.Random(1))

    # Only one patient in the cohort — the sample can never exceed it.
    assert len(report.reconstruction_checks) == 1
    check = report.reconstruction_checks[0]
    assert check.patient_id == patient_id
    assert check.event_count == 1
    assert check.ok is True


def test_reconstruction_checks_samples_at_most_three_of_a_larger_cohort(
    db_session: Session, registered_patient: PatientOnboardingResult, facility_id: uuid.UUID
) -> None:
    programme_id = registered_patient.programme.id
    patient_ids = [registered_patient.patient.id]
    for i in range(4):
        other = Patient(
            facility_id=facility_id,
            full_name=f"Patient {i}",
            phone_e164=f"+91981234{5000 + i}",
            preferred_language="en",
        )
        db_session.add(other)
        db_session.flush()
        patient_ids.append(other.id)

    for patient_id in patient_ids:
        _call_attempt(
            db_session,
            patient_id=patient_id,
            programme_id=programme_id,
            disposition=CallDisposition.COMPLETED,
            created_at=_START,
        )

    report = build_pilot_report(db_session, start=_START, end=_END, rng=random.Random(1))

    assert report.cohort_patient_count == 5
    assert len(report.reconstruction_checks) == 3
    assert len(set(c.patient_id for c in report.reconstruction_checks)) == 3
