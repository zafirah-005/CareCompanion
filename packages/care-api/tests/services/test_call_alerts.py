"""After a call saves answers, the rules engine decides whether an alert is
needed. Real database, the seeded DRAFT rules, no model anywhere."""

from __future__ import annotations

import datetime
import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from care_api.db.enums import (
    AlertSeverity,
    CallDirection,
    CaptureState,
    LanguageCode,
    RuleScopeKind,
    SymptomTrend,
)
from care_api.db.models import Alert, CallAttempt, Patient, Rule, RuleVersion, SymptomReport
from care_api.dev_seed import DRAFT_RULES, ensure_draft_rules
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.schemas.rules import RuleVersionCreate
from care_api.services.call_alerts import raise_alerts_for_call
from care_api.services.dashboard import list_patient_alerts
from care_api.services.errors import NotFoundError
from care_api.services.rules import create_rule_version


def _now() -> datetime.datetime:
    """create_rule_version stamps the real clock, so "now" must be after it. Read
    fresh in each call: a value fixed at import goes stale in a long test run."""
    return datetime.datetime.now(datetime.UTC) + datetime.timedelta(minutes=5)


@pytest.fixture
def patient_id(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> uuid.UUID:
    ensure_draft_rules(db_session, registered_patient.patient.id, clinician_id=actor_user_id)
    return registered_patient.patient.id


def _call(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    patient: uuid.UUID | None = None,
) -> uuid.UUID:
    call = CallAttempt(
        patient_id=patient or registered_patient.patient.id,
        programme_id=registered_patient.programme.id,
        direction=CallDirection.OUTBOUND,
        purpose="morning_checkin",
        language_used=LanguageCode.ENGLISH,
    )
    db_session.add(call)
    db_session.flush()
    return call.id


def _answer(
    db_session: Session,
    patient_id: uuid.UUID,
    call_id: uuid.UUID,
    symptom: str,
    severity: int | None,
    *,
    trend: SymptomTrend = SymptomTrend.UNCHANGED,
    capture: CaptureState = CaptureState.VALUE,
) -> None:
    db_session.add(
        SymptomReport(
            patient_id=patient_id,
            symptom=symptom,
            is_configured=True,
            capture=capture,
            severity=severity,
            trend=trend,
            reported_on=_now().date(),
            call_id=call_id,
        )
    )
    db_session.flush()


def _raise(db_session: Session, patient_id: uuid.UUID, call_id: uuid.UUID) -> list[str]:
    """Run the post-answer pass; return the keys of the rules that raised."""
    raised = raise_alerts_for_call(db_session, patient_id=patient_id, call_id=call_id, now=_now())
    key_by_version = {
        version.id: key
        for version, key in db_session.execute(
            select(RuleVersion, Rule.key).join(Rule, Rule.id == RuleVersion.rule_id)
        ).tuples()
    }
    return sorted(key_by_version[alert.rule_version_id] for alert in raised)


def test_the_draft_rules_are_data_in_the_existing_rule_format(
    db_session: Session, patient_id: uuid.UUID
) -> None:
    rows = db_session.execute(
        select(RuleVersion, Rule.key).join(Rule, Rule.id == RuleVersion.rule_id)
    ).tuples()
    versions = list(rows)

    assert sorted(key for _, key in versions) == sorted(rule.rule_key for rule in DRAFT_RULES)
    assert all(key.startswith("draft-") for _, key in versions)
    assert all(
        v.scope_kind is RuleScopeKind.PATIENT and v.scope_ref == patient_id for v, _ in versions
    )
    assert all(not v.hot for v, _ in versions)


def test_seeding_twice_does_not_pile_up_versions(
    db_session: Session, patient_id: uuid.UUID, actor_user_id: uuid.UUID
) -> None:
    ensure_draft_rules(db_session, patient_id, clinician_id=actor_user_id)

    assert db_session.scalar(select(func.count()).select_from(RuleVersion)) == len(DRAFT_RULES)


def test_pain_of_8_or_more_raises_a_high_alert_that_says_why(
    db_session: Session, registered_patient: PatientOnboardingResult, patient_id: uuid.UUID
) -> None:
    call_id = _call(db_session, registered_patient)
    _answer(db_session, patient_id, call_id, "pain", 8)

    assert _raise(db_session, patient_id, call_id) == ["draft-pain-8-or-more"]

    [alert] = list_patient_alerts(db_session, patient_id)
    assert alert.severity is AlertSeverity.HIGH
    assert alert.triggered_by_call_id == call_id
    assert alert.fact_snapshot["symptoms"]["pain"]["severity"] == 8  # type: ignore[index]
    assert alert.reason == (
        "Draft rule, needs clinician sign-off. "
        "Pain severity (out of 10) is 8 or more (reported: 8)."
    )


def test_breathlessness_of_8_or_more_raises_a_critical_alert(
    db_session: Session, registered_patient: PatientOnboardingResult, patient_id: uuid.UUID
) -> None:
    call_id = _call(db_session, registered_patient)
    _answer(db_session, patient_id, call_id, "breathlessness", 9)

    assert _raise(db_session, patient_id, call_id) == ["draft-breathlessness-8-or-more"]
    [alert] = list_patient_alerts(db_session, patient_id)
    assert alert.severity is AlertSeverity.CRITICAL


@pytest.mark.parametrize(
    ("severity", "expected"),
    [
        (4, []),
        (5, ["draft-pain-5-to-7"]),
        (7, ["draft-pain-5-to-7"]),
        (8, ["draft-pain-8-or-more"]),
    ],
)
def test_pain_thresholds_sit_exactly_where_the_rules_say(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    patient_id: uuid.UUID,
    severity: int,
    expected: list[str],
) -> None:
    call_id = _call(db_session, registered_patient)
    _answer(db_session, patient_id, call_id, "pain", severity)

    assert _raise(db_session, patient_id, call_id) == expected


def test_two_calls_in_a_row_with_worse_breathlessness_raise_a_medium_alert(
    db_session: Session, registered_patient: PatientOnboardingResult, patient_id: uuid.UUID
) -> None:
    first = _call(db_session, registered_patient)
    _answer(db_session, patient_id, first, "breathlessness", 4, trend=SymptomTrend.WORSENED)
    assert _raise(db_session, patient_id, first) == []  # only one worse call so far

    second = _call(db_session, registered_patient)
    _answer(db_session, patient_id, second, "breathlessness", 4, trend=SymptomTrend.WORSENED)
    assert _raise(db_session, patient_id, second) == [
        "draft-breathlessness-worse-two-calls-in-a-row"
    ]
    [alert] = list_patient_alerts(db_session, patient_id)
    assert alert.severity is AlertSeverity.MEDIUM
    assert "breathlessness was reported worse is 2 or more (reported: 2)" in alert.reason


def test_running_twice_for_the_same_call_raises_the_alert_once(
    db_session: Session, registered_patient: PatientOnboardingResult, patient_id: uuid.UUID
) -> None:
    call_id = _call(db_session, registered_patient)
    _answer(db_session, patient_id, call_id, "pain", 9)

    assert _raise(db_session, patient_id, call_id) == ["draft-pain-8-or-more"]
    assert _raise(db_session, patient_id, call_id) == []
    assert len(list_patient_alerts(db_session, patient_id)) == 1


def test_an_old_answer_from_a_previous_call_does_not_alert_on_todays_call(
    db_session: Session, registered_patient: PatientOnboardingResult, patient_id: uuid.UUID
) -> None:
    yesterday = _call(db_session, registered_patient)
    _answer(db_session, patient_id, yesterday, "pain", 9)
    today = _call(db_session, registered_patient)
    _answer(db_session, patient_id, today, "breathlessness", 2)

    assert _raise(db_session, patient_id, today) == []


def test_an_answer_that_was_not_captured_is_never_treated_as_a_number(
    db_session: Session, registered_patient: PatientOnboardingResult, patient_id: uuid.UUID
) -> None:
    call_id = _call(db_session, registered_patient)
    _answer(db_session, patient_id, call_id, "pain", None, capture=CaptureState.NOT_CAPTURED)
    _answer(db_session, patient_id, call_id, "breathlessness", None, capture=CaptureState.REFUSED)

    assert _raise(db_session, patient_id, call_id) == []


def test_hot_rules_are_left_to_the_mid_call_path(
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    patient_id: uuid.UUID,
    actor_user_id: uuid.UUID,
) -> None:
    create_rule_version(
        db_session,
        RuleVersionCreate(
            rule_key="hot-chest-pain",
            scope_kind=RuleScopeKind.PATIENT,
            scope_ref=patient_id,
            condition={
                "kind": "comparison",
                "fact": "symptoms.chest.severity",
                "op": "gte",
                "value": 5,
            },
            severity=AlertSeverity.CRITICAL,
            sla_minutes=5,
            pathway=["treating_doctor"],
            hot=True,
            emergency_content_key="emergency.chest",
        ),
        actor_user_id=actor_user_id,
    )
    call_id = _call(db_session, registered_patient)
    _answer(db_session, patient_id, call_id, "chest", 9)

    assert _raise(db_session, patient_id, call_id) == []
    assert db_session.scalar(select(func.count()).select_from(Alert)) == 0


def test_draft_rules_belong_to_the_demo_patient_alone(
    db_session: Session, registered_patient: PatientOnboardingResult, patient_id: uuid.UUID
) -> None:
    other = Patient(
        facility_id=registered_patient.patient.facility_id,
        full_name="Someone Else",
        phone_e164="+919800000099",
        preferred_language=LanguageCode.ENGLISH,
    )
    db_session.add(other)
    db_session.flush()
    call_id = _call(db_session, registered_patient, other.id)
    _answer(db_session, other.id, call_id, "pain", 10)

    assert _raise(db_session, other.id, call_id) == []


def test_listing_alerts_for_an_unknown_patient_is_not_found(db_session: Session) -> None:
    with pytest.raises(NotFoundError):
        list_patient_alerts(db_session, uuid.uuid4())
