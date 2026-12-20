"""DB-backed tests for the activity layer — the I/O half scheduler's pure
gate/retry decisions feed into. Mirrors notifier's own DB-backed test style
(same conftest shape, real Postgres, skipped when unreachable).
"""

from __future__ import annotations

import datetime
import uuid
import zoneinfo

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

import rules_engine
from care_api.db.enums import (
    AlertSeverity,
    AlertState,
    CallDirection,
    CallDisposition,
    DoseState,
    LanguageCode,
    ProgrammeStatus,
    RuleScopeKind,
)
from care_api.db.models import Alert, AlertEvent, CallAttempt, CareProgramme, RuleVersion
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.schemas.rules import RuleVersionCreate
from care_api.services import alerts as alerts_service
from care_api.services import rules as rules_service
from scheduler.activities import (
    EscalateContactFailureInput,
    MaterialiseCareProgressInput,
    PlaceCallInput,
    ProgrammeNotFoundError,
    RecordSkippedInput,
    SafetyCriticalDeferralInput,
    SchedulerActivities,
)
from scheduler.call_placer import CallOutcome, CallPlacer

_NOW = datetime.datetime(2026, 9, 10, 10, 0, tzinfo=datetime.UTC)


class _FakeCallPlacer:
    """A ``CallPlacer`` a test controls, unlike the honest-but-fixed stub."""

    name = "fake"

    def __init__(self, outcome: CallOutcome) -> None:
        self._outcome = outcome

    def place_call(self, *, to_number: str, purpose: str, language: LanguageCode) -> CallOutcome:
        del to_number, purpose, language
        return self._outcome


def _activities(
    session_factory: sessionmaker[Session], *, call_placer: CallPlacer | None = None
) -> SchedulerActivities:
    return SchedulerActivities(session_factory, call_placer=call_placer)


def test_load_programme_context_reflects_the_active_programme(
    session_factory: sessionmaker[Session],
    registered_patient: PatientOnboardingResult,
    active_programme: CareProgramme,
) -> None:
    activities = _activities(session_factory)
    context = activities.load_programme_context(str(active_programme.id))
    assert context.programme_status == "active"
    assert context.patient_id == str(registered_patient.patient.id)
    assert context.voice_contact_consented is True
    assert context.call_config["check_in_times"] == ["09:00"]


def test_load_programme_context_raises_for_an_unknown_programme(
    session_factory: sessionmaker[Session],
) -> None:
    activities = _activities(session_factory)
    with pytest.raises(ProgrammeNotFoundError):
        activities.load_programme_context(str(uuid.uuid4()))


def test_load_programme_context_reports_missing_consent(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
) -> None:
    # No `active_programme` fixture here — no consent has been granted.
    activities = _activities(session_factory)
    context = activities.load_programme_context(str(registered_patient.programme.id))
    assert context.voice_contact_consented is False


def test_check_safety_critical_false_with_no_open_alerts(
    session_factory: sessionmaker[Session], registered_patient: PatientOnboardingResult
) -> None:
    activities = _activities(session_factory)
    assert activities.check_safety_critical(str(registered_patient.patient.id)) is False


def test_check_safety_critical_true_with_an_open_critical_alert(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
) -> None:
    _make_open_alert(db_session, registered_patient.patient.id, severity=AlertSeverity.CRITICAL)
    db_session.commit()

    activities = _activities(session_factory)
    assert activities.check_safety_critical(str(registered_patient.patient.id)) is True


def test_place_call_records_the_carrier_outcome(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    active_programme: CareProgramme,
) -> None:
    outcome = CallOutcome(
        carrier_call_id="carrier-123",
        disposition=CallDisposition.COMPLETED,
        answered_by_patient=True,
        language_used=LanguageCode.MARATHI,
    )
    activities = _activities(session_factory, call_placer=_FakeCallPlacer(outcome))

    result = activities.place_call(
        PlaceCallInput(
            patient_id=str(registered_patient.patient.id),
            programme_id=str(active_programme.id),
            purpose="daily_checkin",
            attempt_number=1,
            phone_e164="+919812345678",
            language="mr",
        )
    )

    assert result.disposition == "completed"
    call = db_session.get(CallAttempt, uuid.UUID(result.call_attempt_id))
    assert call is not None
    assert call.disposition is CallDisposition.COMPLETED
    assert call.carrier_call_id == "carrier-123"
    assert call.direction is CallDirection.OUTBOUND


def test_record_skipped_attempt_writes_a_row_with_no_carrier_call(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    active_programme: CareProgramme,
) -> None:
    activities = _activities(session_factory)
    result = activities.record_skipped_attempt(
        RecordSkippedInput(
            patient_id=str(registered_patient.patient.id),
            programme_id=str(active_programme.id),
            purpose="daily_checkin",
            attempt_number=1,
            disposition=CallDisposition.SKIPPED_DND.value,
        )
    )
    call = db_session.get(CallAttempt, uuid.UUID(result.call_attempt_id))
    assert call is not None
    assert call.disposition is CallDisposition.SKIPPED_DND
    assert call.carrier_call_id is None
    assert call.started_at is None


def test_compute_consecutive_failures_counts_from_most_recent(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    active_programme: CareProgramme,
) -> None:
    _seed_call(
        db_session,
        registered_patient.patient.id,
        active_programme.id,
        CallDisposition.COMPLETED,
        at=_NOW,
    )
    _seed_call(
        db_session,
        registered_patient.patient.id,
        active_programme.id,
        CallDisposition.NO_ANSWER,
        at=_NOW + datetime.timedelta(hours=1),
    )
    _seed_call(
        db_session,
        registered_patient.patient.id,
        active_programme.id,
        CallDisposition.BUSY,
        at=_NOW + datetime.timedelta(hours=2),
    )
    db_session.commit()

    activities = _activities(session_factory)
    assert activities.compute_consecutive_failures(str(registered_patient.patient.id)) == 2


def test_note_safety_critical_deferral_appends_to_open_critical_alerts(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
) -> None:
    alert = _make_open_alert(
        db_session, registered_patient.patient.id, severity=AlertSeverity.CRITICAL
    )
    db_session.commit()

    activities = _activities(session_factory)
    touched = activities.note_safety_critical_deferral(
        SafetyCriticalDeferralInput(
            patient_id=str(registered_patient.patient.id), now_iso=_NOW.isoformat()
        )
    )
    assert touched == 1
    events = (
        db_session.execute(select(AlertEvent).where(AlertEvent.alert_id == alert.id))
        .scalars()
        .all()
    )
    assert any(e.kind == "contact_deferred_safety_critical" for e in events)


def test_escalate_contact_failure_only_fires_a_clinician_authored_rule(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
) -> None:
    """No rule configured for contact failure => no alert. This is the
    CLAUDE.md-mandated shape: scheduler never invents escalation severity or
    pathway itself, only feeds the fact through rules_engine."""
    activities = _activities(session_factory)
    created = activities.escalate_contact_failure(
        EscalateContactFailureInput(
            patient_id=str(registered_patient.patient.id),
            programme_id=str(registered_patient.programme.id),
            consecutive_failures=5,
            last_call_attempt_id=None,
            now_iso=_NOW.isoformat(),
        )
    )
    assert created == 0


def test_escalate_contact_failure_fires_and_dispatches_a_configured_rule(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
) -> None:
    rules_service.create_rule_version(
        db_session,
        RuleVersionCreate(
            rule_key="repeated-contact-failure",
            scope_kind=RuleScopeKind.GLOBAL,
            condition={
                "kind": "comparison",
                "fact": "contact.consecutive_failures",
                "op": "gte",
                "value": 3,
            },
            severity=AlertSeverity.HIGH,
            sla_minutes=60,
            pathway=["caregiver"],
            hot=False,
        ),
        actor_user_id=None,
    )
    # create_rule_version stamps the real wall-clock time, but this test lives at
    # the fixed _NOW. Without this the rule only "takes effect" after _NOW, the
    # engine skips it, and the test passes or fails depending on today's date.
    for version in db_session.scalars(select(RuleVersion)):
        version.effective_from = _NOW - datetime.timedelta(days=1)
    db_session.commit()

    activities = _activities(session_factory)
    created = activities.escalate_contact_failure(
        EscalateContactFailureInput(
            patient_id=str(registered_patient.patient.id),
            programme_id=str(registered_patient.programme.id),
            consecutive_failures=3,
            last_call_attempt_id=None,
            now_iso=_NOW.isoformat(),
        )
    )
    assert created == 1
    alerts = (
        db_session.execute(select(Alert).where(Alert.patient_id == registered_patient.patient.id))
        .scalars()
        .all()
    )
    assert len(alerts) == 1
    assert alerts[0].severity is AlertSeverity.HIGH


def test_run_escalation_sweep_runs_with_no_open_alerts(
    session_factory: sessionmaker[Session],
) -> None:
    activities = _activities(session_factory)
    assert activities.run_escalation_sweep(_NOW.isoformat()) == 0


def test_materialise_care_progress_writes_a_row_for_an_active_patient_with_data(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    active_programme: CareProgramme,
) -> None:
    from care_api.db.models import CareProgressDaily, DoseEvent, Medication, MedicationSchedule

    day = datetime.date(2026, 9, 9)
    ist = zoneinfo.ZoneInfo("Asia/Kolkata")

    medication = Medication(programme_id=active_programme.id, name="Metformin")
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
            patient_id=registered_patient.patient.id,
            schedule_id=schedule.id,
            scheduled_for=datetime.datetime(2026, 9, 9, 8, tzinfo=ist),
            state=DoseState.TAKEN,
        )
    )
    db_session.add(
        CallAttempt(
            patient_id=registered_patient.patient.id,
            programme_id=active_programme.id,
            direction=CallDirection.OUTBOUND,
            purpose="daily_checkin",
            disposition=CallDisposition.COMPLETED,
            created_at=datetime.datetime(2026, 9, 9, 9, tzinfo=ist),
        )
    )
    db_session.commit()

    activities = _activities(session_factory)
    written = activities.materialise_care_progress(
        MaterialiseCareProgressInput(
            day_iso=day.isoformat(), now_iso=datetime.datetime(2026, 9, 10, tzinfo=ist).isoformat()
        )
    )

    assert written == 1
    row = db_session.execute(
        select(CareProgressDaily).where(
            CareProgressDaily.patient_id == registered_patient.patient.id,
            CareProgressDaily.on_date == day,
        )
    ).scalar_one()
    assert row.score is not None


def test_materialise_care_progress_writes_nothing_when_no_active_programmes(
    session_factory: sessionmaker[Session],
) -> None:
    activities = _activities(session_factory)
    written = activities.materialise_care_progress(
        MaterialiseCareProgressInput(day_iso="2026-09-09", now_iso=_NOW.isoformat())
    )
    assert written == 0


def test_dispatch_daily_caregiver_summaries_sends_to_a_consented_caregiver(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    active_programme: CareProgramme,
) -> None:
    from care_api.db.enums import ConsentPurpose, ConsentState
    from care_api.db.models import Caregiver, Consent

    db_session.add(
        Consent(
            patient_id=registered_patient.patient.id,
            purpose=ConsentPurpose.CAREGIVER_DISCLOSURE,
            state=ConsentState.GRANTED,
            notice_version="dpdp-v1",
            notice_language="mr",
        )
    )
    db_session.add(
        Caregiver(
            patient_id=registered_patient.patient.id,
            full_name="Meena Patil",
            relationship="daughter",
            phone_e164="+919812345679",
            authorised_categories=["medication"],
            is_primary=True,
        )
    )
    db_session.commit()

    activities = _activities(session_factory)
    sent = activities.dispatch_daily_caregiver_summaries(
        MaterialiseCareProgressInput(day_iso="2026-09-09", now_iso=_NOW.isoformat())
    )
    assert sent == 1


def test_dispatch_daily_caregiver_summaries_sends_nothing_without_consent(
    session_factory: sessionmaker[Session],
    active_programme: CareProgramme,
) -> None:
    activities = _activities(session_factory)
    sent = activities.dispatch_daily_caregiver_summaries(
        MaterialiseCareProgressInput(day_iso="2026-09-09", now_iso=_NOW.isoformat())
    )
    assert sent == 0


def _make_open_alert(session: Session, patient_id: uuid.UUID, *, severity: AlertSeverity) -> Alert:
    rule_version = rules_service.create_rule_version(
        session,
        RuleVersionCreate(
            rule_key=f"test-rule-{uuid.uuid4()}",
            scope_kind=RuleScopeKind.GLOBAL,
            condition={
                "kind": "comparison",
                "fact": "contact.consecutive_failures",
                "op": "gte",
                "value": 0,
            },
            severity=severity,
            sla_minutes=30,
            pathway=["caregiver"],
            hot=False,
        ),
        actor_user_id=None,
    )
    engine_alert = rules_engine.Alert(
        rule_id=rule_version.rule_key,
        rule_version=1,
        patient_id=patient_id,
        severity=rules_engine.AlertSeverity(severity.value),
        triggered_at=_NOW,
        sla_due_at=_NOW + datetime.timedelta(minutes=30),
        pathway=("caregiver",),
        hot=False,
        fact_snapshot=rules_engine.FactSnapshot(
            patient_id=patient_id, cohort_ids=frozenset(), as_of=_NOW
        ),
    )
    alert_read = alerts_service.record_alert(
        session, engine_alert=engine_alert, rule_version=rule_version
    )
    alert = session.get(Alert, alert_read.id)
    assert alert is not None
    assert alert.state is AlertState.OPEN
    return alert


def _seed_call(
    session: Session,
    patient_id: uuid.UUID,
    programme_id: uuid.UUID,
    disposition: CallDisposition,
    *,
    at: datetime.datetime,
) -> None:
    session.add(
        CallAttempt(
            patient_id=patient_id,
            programme_id=programme_id,
            direction=CallDirection.OUTBOUND,
            purpose="daily_checkin",
            attempt_number=1,
            disposition=disposition,
            created_at=at,
        )
    )
    session.flush()


# --------------------------------------------------------------------------- #
# 4.3: complete_expired_programmes — the end-date half of programme completion
# --------------------------------------------------------------------------- #


def test_complete_expired_programmes_completes_ones_past_their_end_date(
    session_factory: sessionmaker[Session],
    db_session: Session,
    active_programme: CareProgramme,
) -> None:
    active_programme.ends_on = datetime.date(2026, 9, 9)
    db_session.commit()

    activities = _activities(session_factory)
    completed = activities.complete_expired_programmes("2026-09-10")

    assert completed == 1
    db_session.refresh(active_programme)
    assert active_programme.status is ProgrammeStatus.COMPLETED


def test_complete_expired_programmes_leaves_ones_not_yet_ended(
    session_factory: sessionmaker[Session],
    db_session: Session,
    active_programme: CareProgramme,
) -> None:
    active_programme.ends_on = datetime.date(2026, 12, 31)
    db_session.commit()

    activities = _activities(session_factory)
    completed = activities.complete_expired_programmes("2026-09-10")

    assert completed == 0
    db_session.refresh(active_programme)
    assert active_programme.status is ProgrammeStatus.ACTIVE
