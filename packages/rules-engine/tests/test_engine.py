from __future__ import annotations

import datetime
import uuid

from rules_engine.conditions import Comparison, ConditionOp
from rules_engine.engine import evaluate, replay
from rules_engine.facts import (
    AdherenceFact,
    CaptureState,
    ContactFact,
    FactSnapshot,
    ProgressFact,
    SymptomFact,
    SymptomTrend,
)
from rules_engine.rules import AlertSeverity, RuleScopeKind, RuleVersion, Scope

_PATIENT = uuid.uuid4()
_OTHER_PATIENT = uuid.uuid4()
_COHORT = uuid.uuid4()
_OTHER_COHORT = uuid.uuid4()
_NOW = datetime.datetime(2026, 9, 9, 10, 0, tzinfo=datetime.UTC)

_BREATHLESSNESS_HIGH = Comparison("symptoms.breathlessness.severity", ConditionOp.GTE, 7)


def _facts(**overrides: object) -> FactSnapshot:
    defaults: dict[str, object] = dict(
        patient_id=_PATIENT,
        cohort_ids=frozenset({_COHORT}),
        as_of=_NOW,
        symptoms={},
        adherence=AdherenceFact(0, 0, 0),
        contact=ContactFact(0),
        progress=ProgressFact(None, None, None),
    )
    defaults.update(overrides)
    return FactSnapshot(**defaults)  # type: ignore[arg-type]


def _rule(**overrides: object) -> RuleVersion:
    defaults: dict[str, object] = dict(
        rule_id="breathlessness-worsening",
        version=1,
        effective_from=_NOW - datetime.timedelta(days=1),
        scope=Scope(RuleScopeKind.GLOBAL, None),
        condition=_BREATHLESSNESS_HIGH,
        severity=AlertSeverity.HIGH,
        sla_minutes=30,
        pathway=("caregiver", "treating_doctor"),
        hot=False,
    )
    defaults.update(overrides)
    return RuleVersion(**defaults)  # type: ignore[arg-type]


def test_evaluate_no_rules_no_alerts() -> None:
    assert evaluate(_facts(), [], _NOW) == ()


def test_evaluate_condition_false_no_alert() -> None:
    facts = _facts(
        symptoms={"breathlessness": SymptomFact(CaptureState.VALUE, 3, SymptomTrend.UNCHANGED, 0)}
    )
    assert evaluate(facts, [_rule()], _NOW) == ()


def test_evaluate_condition_true_emits_alert() -> None:
    facts = _facts(symptoms=_triggering_symptoms())
    alerts = evaluate(facts, [_rule()], _NOW)
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert.rule_id == "breathlessness-worsening"
    assert alert.rule_version == 1
    assert alert.patient_id == _PATIENT
    assert alert.severity == AlertSeverity.HIGH
    assert alert.triggered_at == _NOW
    assert alert.sla_due_at == _NOW + datetime.timedelta(minutes=30)
    assert alert.pathway == ("caregiver", "treating_doctor")
    assert alert.hot is False
    assert alert.fact_snapshot is facts


def test_scope_global_matches_any_patient() -> None:
    facts = _facts(symptoms=_triggering_symptoms())
    rule = _rule(scope=Scope(RuleScopeKind.GLOBAL, None))
    assert len(evaluate(facts, [rule], _NOW)) == 1


def test_scope_patient_match_and_mismatch() -> None:
    facts = _facts(symptoms=_triggering_symptoms())
    matching = _rule(scope=Scope(RuleScopeKind.PATIENT, _PATIENT))
    mismatching = _rule(scope=Scope(RuleScopeKind.PATIENT, _OTHER_PATIENT))
    assert len(evaluate(facts, [matching], _NOW)) == 1
    assert evaluate(facts, [mismatching], _NOW) == ()


def test_scope_cohort_match_and_mismatch() -> None:
    facts = _facts(symptoms=_triggering_symptoms())
    matching = _rule(scope=Scope(RuleScopeKind.COHORT, _COHORT))
    mismatching = _rule(scope=Scope(RuleScopeKind.COHORT, _OTHER_COHORT))
    assert len(evaluate(facts, [matching], _NOW)) == 1
    assert evaluate(facts, [mismatching], _NOW) == ()


def test_future_effective_from_is_not_yet_in_force() -> None:
    facts = _facts(symptoms=_triggering_symptoms())
    future = _rule(effective_from=_NOW + datetime.timedelta(days=1))
    assert evaluate(facts, [future], _NOW) == ()


def test_latest_effective_version_wins_by_date() -> None:
    facts = _facts(symptoms=_triggering_symptoms())
    v1 = _rule(version=1, effective_from=_NOW - datetime.timedelta(days=10), sla_minutes=60)
    v2 = _rule(version=2, effective_from=_NOW - datetime.timedelta(days=1), sla_minutes=15)
    alerts = evaluate(facts, [v1, v2], _NOW)
    assert len(alerts) == 1
    assert alerts[0].rule_version == 2
    assert alerts[0].sla_due_at == _NOW + datetime.timedelta(minutes=15)


def test_latest_effective_version_ties_broken_by_version_number() -> None:
    facts = _facts(symptoms=_triggering_symptoms())
    same_date = _NOW - datetime.timedelta(days=1)
    v1 = _rule(version=1, effective_from=same_date, sla_minutes=60)
    v2 = _rule(version=2, effective_from=same_date, sla_minutes=15)
    alerts = evaluate(facts, [v1, v2], _NOW)
    assert len(alerts) == 1
    assert alerts[0].rule_version == 2


def test_version_selection_is_order_independent() -> None:
    # v2 (later effective_from) arrives BEFORE v1 in the input list — v1 must
    # not displace the already-current v2 as the incumbent.
    facts = _facts(symptoms=_triggering_symptoms())
    v1 = _rule(version=1, effective_from=_NOW - datetime.timedelta(days=10), sla_minutes=60)
    v2 = _rule(version=2, effective_from=_NOW - datetime.timedelta(days=1), sla_minutes=15)
    alerts = evaluate(facts, [v2, v1], _NOW)
    assert len(alerts) == 1
    assert alerts[0].rule_version == 2


def test_distinct_rule_ids_each_evaluated() -> None:
    facts = _facts(symptoms=_triggering_symptoms())
    a = _rule(rule_id="rule-a")
    b = _rule(rule_id="rule-b")
    alerts = evaluate(facts, [a, b], _NOW)
    assert {alert.rule_id for alert in alerts} == {"rule-a", "rule-b"}


def test_replay_reevaluates_a_specific_historical_version() -> None:
    facts = _facts(symptoms=_triggering_symptoms())
    old_version = _rule(
        version=1, sla_minutes=999, effective_from=_NOW - datetime.timedelta(days=100)
    )
    historical_now = _NOW - datetime.timedelta(days=50)
    alert = replay(facts, old_version, historical_now)
    assert alert is not None
    assert alert.rule_version == 1
    assert alert.triggered_at == historical_now
    assert alert.sla_due_at == historical_now + datetime.timedelta(minutes=999)


def test_replay_returns_none_when_condition_or_scope_does_not_hold() -> None:
    facts = _facts()  # no triggering symptom
    assert replay(facts, _rule(), _NOW) is None
    triggering = _facts(symptoms=_triggering_symptoms())
    wrong_patient = _rule(scope=Scope(RuleScopeKind.PATIENT, _OTHER_PATIENT))
    assert replay(triggering, wrong_patient, _NOW) is None


def _triggering_symptoms() -> dict[str, SymptomFact]:
    return {"breathlessness": SymptomFact(CaptureState.VALUE, 8, SymptomTrend.WORSENED, 2)}
