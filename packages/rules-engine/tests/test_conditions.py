from __future__ import annotations

import datetime
import uuid

import pytest

from rules_engine.conditions import (
    AllOf,
    AnyOf,
    Comparison,
    ConditionOp,
    InvalidConditionError,
    Not,
    evaluate_condition,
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

_PATIENT = uuid.uuid4()
_NOW = datetime.datetime(2026, 9, 9, tzinfo=datetime.UTC)


def _facts() -> FactSnapshot:
    return FactSnapshot(
        patient_id=_PATIENT,
        cohort_ids=frozenset(),
        as_of=_NOW,
        symptoms={
            "breathlessness": SymptomFact(CaptureState.VALUE, 6, SymptomTrend.WORSENED, 3),
            "cough": SymptomFact(CaptureState.NOT_CAPTURED, None, SymptomTrend.UNKNOWN, 0),
        },
        adherence=AdherenceFact(taken_streak_days=5, missed_count_7d=1, missed_count_30d=2),
        contact=ContactFact(consecutive_failures=0),
        progress=ProgressFact(latest_score=0.7, trend_7d=None, trend_30d=None),
    )


def test_comparison_eq_true_and_false() -> None:
    facts = _facts()
    assert evaluate_condition(
        Comparison("symptoms.breathlessness.trend", ConditionOp.EQ, SymptomTrend.WORSENED), facts
    )
    assert not evaluate_condition(
        Comparison("symptoms.breathlessness.trend", ConditionOp.EQ, SymptomTrend.IMPROVED), facts
    )


def test_comparison_ne() -> None:
    facts = _facts()
    assert evaluate_condition(
        Comparison("symptoms.breathlessness.severity", ConditionOp.NE, 0), facts
    )


def test_comparison_ordering_ops() -> None:
    facts = _facts()
    assert evaluate_condition(
        Comparison("symptoms.breathlessness.severity", ConditionOp.GT, 5), facts
    )
    assert evaluate_condition(
        Comparison("symptoms.breathlessness.severity", ConditionOp.GTE, 6), facts
    )
    assert evaluate_condition(
        Comparison("symptoms.breathlessness.severity", ConditionOp.LT, 7), facts
    )
    assert evaluate_condition(
        Comparison("symptoms.breathlessness.severity", ConditionOp.LTE, 6), facts
    )
    assert not evaluate_condition(
        Comparison("symptoms.breathlessness.severity", ConditionOp.GT, 6), facts
    )


def test_comparison_in_true_and_false() -> None:
    facts = _facts()
    assert evaluate_condition(
        Comparison("symptoms.breathlessness.severity", ConditionOp.IN, (5, 6, 7)), facts
    )
    assert not evaluate_condition(
        Comparison("symptoms.breathlessness.severity", ConditionOp.IN, (1, 2, 3)), facts
    )


def test_comparison_in_requires_tuple() -> None:
    with pytest.raises(InvalidConditionError):
        evaluate_condition(
            Comparison("symptoms.breathlessness.severity", ConditionOp.IN, 6),
            _facts(),  # type: ignore[arg-type]
        )


def test_comparison_missing_value_never_matches() -> None:
    # "cough" was not captured this call — severity resolves to None, and no
    # comparison against a value we don't have is allowed to come back True.
    facts = _facts()
    assert not evaluate_condition(Comparison("symptoms.cough.severity", ConditionOp.GT, 0), facts)
    assert not evaluate_condition(
        Comparison("symptoms.cough.severity", ConditionOp.EQ, None), facts
    )


def test_comparison_ordering_rejects_non_numeric_operands() -> None:
    with pytest.raises(InvalidConditionError):
        evaluate_condition(
            Comparison("symptoms.breathlessness.trend", ConditionOp.GT, SymptomTrend.IMPROVED),
            _facts(),
        )


def test_all_of() -> None:
    facts = _facts()
    condition = AllOf(
        (
            Comparison("symptoms.breathlessness.severity", ConditionOp.GTE, 5),
            Comparison("contact.consecutive_failures", ConditionOp.EQ, 0),
        )
    )
    assert evaluate_condition(condition, facts)
    condition_false = AllOf(
        (
            Comparison("symptoms.breathlessness.severity", ConditionOp.GTE, 5),
            Comparison("contact.consecutive_failures", ConditionOp.EQ, 9),
        )
    )
    assert not evaluate_condition(condition_false, facts)


def test_any_of() -> None:
    facts = _facts()
    condition = AnyOf(
        (
            Comparison("contact.consecutive_failures", ConditionOp.EQ, 9),
            Comparison("progress.latest_score", ConditionOp.LT, 1.0),
        )
    )
    assert evaluate_condition(condition, facts)
    condition_false = AnyOf(
        (
            Comparison("contact.consecutive_failures", ConditionOp.EQ, 9),
            Comparison("progress.latest_score", ConditionOp.GT, 1.0),
        )
    )
    assert not evaluate_condition(condition_false, facts)


def test_not() -> None:
    facts = _facts()
    inner = Comparison("contact.consecutive_failures", ConditionOp.EQ, 0)
    assert not evaluate_condition(Not(inner), facts)
    assert evaluate_condition(
        Not(Comparison("contact.consecutive_failures", ConditionOp.EQ, 9)), facts
    )
