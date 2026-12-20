"""ES-01..03: rule authoring and the pure-evaluation bridge.

``registered_patient`` and ``facility_id`` come from ``conftest.py``.
"""

from __future__ import annotations

import datetime
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import AlertSeverity, RuleScopeKind
from care_api.db.models import AuditLog
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.schemas.rules import RuleVersionCreate
from care_api.services import rules as rules_service
from care_api.services.errors import InvalidRuleVersionError
from care_api.services.rules import evaluate_rules
from rules_engine.facts import (
    AdherenceFact,
    CaptureState,
    ContactFact,
    FactSnapshot,
    ProgressFact,
    SymptomFact,
    SymptomTrend,
)

# Safely after create_rule_version's own effective_from=now() at insert time,
# whenever the test actually runs.
_NOW = datetime.datetime(2030, 1, 1, tzinfo=datetime.UTC)

_BREATHLESSNESS_HOT = {
    "kind": "comparison",
    "fact": "symptoms.breathlessness.severity",
    "op": "gte",
    "value": 8,
}


def _facts(patient_id: uuid.UUID, *, severity: int) -> FactSnapshot:
    return FactSnapshot(
        patient_id=patient_id,
        cohort_ids=frozenset(),
        as_of=_NOW,
        symptoms={
            "breathlessness": SymptomFact(CaptureState.VALUE, severity, SymptomTrend.UNKNOWN, 0)
        },
        adherence=AdherenceFact(0, 0, 0),
        contact=ContactFact(0),
        progress=ProgressFact(None, None, None),
    )


def _global_rule(*, hot: bool = True, key: str = "breathlessness-worsening") -> RuleVersionCreate:
    return RuleVersionCreate(
        rule_key=key,
        scope_kind=RuleScopeKind.GLOBAL,
        condition=_BREATHLESSNESS_HOT,
        severity=AlertSeverity.CRITICAL,
        sla_minutes=30,
        pathway=["caregiver", "treating_doctor"],
        hot=hot,
        emergency_content_key="emergency.chest_pain" if hot else None,
    )


def test_create_rule_version_creates_the_rule_on_first_use(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    created = rules_service.create_rule_version(db_session, _global_rule(), actor_user_id=None)
    assert created.engine_version.version == 1
    assert created.rule_key == "breathlessness-worsening"
    assert created.emergency_content_key == "emergency.chest_pain"


def test_create_rule_version_increments_version_for_the_same_key(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    first = rules_service.create_rule_version(db_session, _global_rule(), actor_user_id=None)
    second = rules_service.create_rule_version(db_session, _global_rule(), actor_user_id=None)
    assert first.engine_version.version == 1
    assert second.engine_version.version == 2


@pytest.mark.parametrize(
    "payload_kwargs",
    [
        {"scope_kind": RuleScopeKind.PATIENT, "scope_ref": None},
        {"scope_kind": RuleScopeKind.GLOBAL, "scope_ref": uuid.uuid4()},
    ],
)
def test_create_rule_version_rejects_scope_ref_mismatch(
    db_session: Session, actor_user_id: uuid.UUID, payload_kwargs: dict[str, object]
) -> None:
    payload = _global_rule().model_copy(update=payload_kwargs)
    with pytest.raises(InvalidRuleVersionError):
        rules_service.create_rule_version(db_session, payload, actor_user_id=None)


@pytest.mark.parametrize(
    "payload_kwargs",
    [
        {"hot": True, "emergency_content_key": None},
        {"hot": False, "emergency_content_key": "emergency.chest_pain"},
    ],
)
def test_create_rule_version_rejects_hot_content_key_mismatch(
    db_session: Session, actor_user_id: uuid.UUID, payload_kwargs: dict[str, object]
) -> None:
    payload = _global_rule().model_copy(update=payload_kwargs)
    with pytest.raises(InvalidRuleVersionError):
        rules_service.create_rule_version(db_session, payload, actor_user_id=None)


def test_evaluate_rules_fires_a_global_hot_rule(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    rules_service.create_rule_version(db_session, _global_rule(), actor_user_id=None)
    patient_id = registered_patient.patient.id

    results = evaluate_rules(db_session, facts=_facts(patient_id, severity=9), now=_NOW)

    assert len(results) == 1
    alert, rule_version = results[0]
    assert alert.hot is True
    assert alert.severity.value == "critical"
    assert alert.patient_id == patient_id
    assert rule_version.emergency_content_key == "emergency.chest_pain"


def test_evaluate_rules_does_not_fire_below_threshold(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    rules_service.create_rule_version(db_session, _global_rule(), actor_user_id=None)
    patient_id = registered_patient.patient.id

    results = evaluate_rules(db_session, facts=_facts(patient_id, severity=3), now=_NOW)

    assert results == ()


def test_evaluate_rules_ignores_a_rule_scoped_to_a_different_patient(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    other_patient = uuid.uuid4()
    rules_service.create_rule_version(
        db_session,
        _global_rule().model_copy(
            update={"scope_kind": RuleScopeKind.PATIENT, "scope_ref": other_patient}
        ),
        actor_user_id=None,
    )

    results = evaluate_rules(
        db_session, facts=_facts(registered_patient.patient.id, severity=9), now=_NOW
    )
    assert results == ()


def test_create_rule_version_writes_before_and_after_to_audit_log(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    first = rules_service.create_rule_version(
        db_session, _global_rule(hot=False), actor_user_id=actor_user_id
    )
    second = rules_service.create_rule_version(
        db_session, _global_rule(hot=True), actor_user_id=actor_user_id
    )

    rows = (
        db_session.execute(
            select(AuditLog)
            .where(AuditLog.subject_table == "rule_versions")
            .order_by(AuditLog.occurred_at)
        )
        .scalars()
        .all()
    )
    assert len(rows) == 2
    assert rows[0].subject_id == first.db_id
    assert rows[0].before_value is None
    assert rows[0].after_value["version"] == 1

    assert rows[1].subject_id == second.db_id
    assert rows[1].before_value is not None
    assert rows[1].before_value["version"] == 1
    assert rows[1].after_value["version"] == 2


def test_evaluate_rules_picks_the_latest_version(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    rules_service.create_rule_version(db_session, _global_rule(hot=False), actor_user_id=None)
    rules_service.create_rule_version(db_session, _global_rule(hot=True), actor_user_id=None)

    results = evaluate_rules(
        db_session, facts=_facts(registered_patient.patient.id, severity=9), now=_NOW
    )
    assert len(results) == 1
    assert results[0][0].hot is True
