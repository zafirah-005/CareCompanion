from __future__ import annotations

import pytest

from rules_engine.conditions import AllOf, AnyOf, Comparison, ConditionOp, Not
from rules_engine.facts import CaptureState, SymptomTrend
from rules_engine.serialization import (
    InvalidConditionShapeError,
    condition_from_dict,
    condition_to_dict,
)

_BREATHLESSNESS_HIGH = Comparison("symptoms.breathlessness.severity", ConditionOp.GTE, 7)
_WORSENED = Comparison("symptoms.breathlessness.trend", ConditionOp.EQ, SymptomTrend.WORSENED)
_NOT_CAPTURED = Comparison("vitals.spo2.capture", ConditionOp.NE, CaptureState.NOT_CAPTURED)


@pytest.mark.parametrize(
    "condition",
    [
        _BREATHLESSNESS_HIGH,
        _WORSENED,
        _NOT_CAPTURED,
        Comparison("symptoms.breathlessness.severity", ConditionOp.IN, (5, 6, 7)),
        AllOf((_BREATHLESSNESS_HIGH, _WORSENED)),
        AnyOf((_BREATHLESSNESS_HIGH, _NOT_CAPTURED)),
        Not(_WORSENED),
        AllOf((AnyOf((_BREATHLESSNESS_HIGH, _WORSENED)), Not(_NOT_CAPTURED))),
    ],
)
def test_condition_round_trips_through_json_shape(condition: object) -> None:
    as_dict = condition_to_dict(condition)  # type: ignore[arg-type]
    assert condition_from_dict(as_dict) == condition


def test_comparison_to_dict_uses_plain_json_values() -> None:
    assert condition_to_dict(_WORSENED) == {
        "kind": "comparison",
        "fact": "symptoms.breathlessness.trend",
        "op": "eq",
        "value": "worsened",
    }


def test_in_value_serialises_as_a_list_not_a_tuple() -> None:
    as_dict = condition_to_dict(Comparison("x", ConditionOp.IN, (1, 2, 3)))
    assert as_dict["value"] == [1, 2, 3]


def test_unknown_kind_is_rejected() -> None:
    with pytest.raises(InvalidConditionShapeError):
        condition_from_dict({"kind": "maybe"})


def test_comparison_missing_fact_is_rejected() -> None:
    with pytest.raises(InvalidConditionShapeError):
        condition_from_dict({"kind": "comparison", "op": "eq", "value": 1})


def test_not_missing_condition_is_rejected() -> None:
    with pytest.raises(InvalidConditionShapeError):
        condition_from_dict({"kind": "not"})


def test_all_of_missing_conditions_is_rejected() -> None:
    with pytest.raises(InvalidConditionShapeError):
        condition_from_dict({"kind": "all_of"})


def test_plain_string_value_is_neither_capture_state_nor_trend() -> None:
    # A comparison value can be a bare string fact (FactValue includes str)
    # that happens not to spell a CaptureState or SymptomTrend member — it
    # must round-trip as exactly that string, not be coerced into either enum.
    condition = Comparison("symptoms.other.verbatim", ConditionOp.EQ, "chest pain")
    as_dict = condition_to_dict(condition)
    assert as_dict["value"] == "chest pain"
    assert condition_from_dict(as_dict) == condition
