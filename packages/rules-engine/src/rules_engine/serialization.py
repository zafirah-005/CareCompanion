"""JSON <-> :class:`Condition` — the bridge between a clinician-authored rule
stored as ``rule_versions.condition`` (JSONB, per CLAUDE.md: "A rule is data,
never code") and the typed tree :func:`rules_engine.conditions.evaluate_condition`
walks.

Kept in rules-engine, not the caller: the wire shape is part of what "a rule
is data" means, and belongs next to the tree it round-trips, not duplicated in
every service that reads rule_versions.
"""

from __future__ import annotations

from typing import Any

from rules_engine.conditions import AllOf, AnyOf, Comparison, Condition, ConditionOp, Not
from rules_engine.facts import CaptureState, SymptomTrend


class InvalidConditionShapeError(ValueError):
    """The stored JSON does not match any known condition shape — a
    clinician-authoring or migration error, never guessed at."""


def condition_from_dict(data: dict[str, Any]) -> Condition:
    kind = data.get("kind")
    if kind == "comparison":
        return Comparison(
            fact=_require_str(data, "fact"),
            op=ConditionOp(_require_str(data, "op")),
            value=_value_from_json(data.get("value")),
        )
    if kind == "all_of":
        return AllOf(tuple(condition_from_dict(c) for c in _require_list(data, "conditions")))
    if kind == "any_of":
        return AnyOf(tuple(condition_from_dict(c) for c in _require_list(data, "conditions")))
    if kind == "not":
        return Not(condition_from_dict(_require_dict(data, "condition")))
    raise InvalidConditionShapeError(f"unknown condition kind: {kind!r}")


def condition_to_dict(condition: Condition) -> dict[str, Any]:
    match condition:
        case Comparison(fact=fact, op=op, value=value):
            return {
                "kind": "comparison",
                "fact": fact,
                "op": op.value,
                "value": _value_to_json(value),
            }
        case AllOf(conditions=conditions):
            return {"kind": "all_of", "conditions": [condition_to_dict(c) for c in conditions]}
        case AnyOf(conditions=conditions):
            return {"kind": "any_of", "conditions": [condition_to_dict(c) for c in conditions]}
        case Not(condition=inner):
            return {"kind": "not", "condition": condition_to_dict(inner)}
        case _:  # pragma: no cover — Condition is exhaustive over these four types
            raise AssertionError("unreachable")


# A JSON scalar carries no type tag, so a stored string must be checked against
# the two closed vocabularies a comparison value can honestly mean (a capture
# state or a symptom trend) before falling back to "it really is just a
# string" — never guessed, always a fixed, ordered set of possibilities.
def _value_from_json(value: Any) -> Any:
    if isinstance(value, list):
        return tuple(_value_from_json(v) for v in value)
    if isinstance(value, str):
        if value in _CAPTURE_STATE_VALUES:
            return CaptureState(value)
        if value in _SYMPTOM_TREND_VALUES:
            return SymptomTrend(value)
        return value
    return value


def _value_to_json(value: Any) -> Any:
    if isinstance(value, tuple):
        return [_value_to_json(v) for v in value]
    if isinstance(value, CaptureState | SymptomTrend):
        return value.value
    return value


_CAPTURE_STATE_VALUES = {member.value for member in CaptureState}
_SYMPTOM_TREND_VALUES = {member.value for member in SymptomTrend}


def _require_str(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str):
        raise InvalidConditionShapeError(f"{key!r} must be a string, got {value!r}")
    return value


def _require_list(data: dict[str, Any], key: str) -> list[Any]:
    value = data.get(key)
    if not isinstance(value, list):
        raise InvalidConditionShapeError(f"{key!r} must be a list, got {value!r}")
    return value


def _require_dict(data: dict[str, Any], key: str) -> dict[str, Any]:
    value = data.get(key)
    if not isinstance(value, dict):
        raise InvalidConditionShapeError(f"{key!r} must be an object, got {value!r}")
    return value
