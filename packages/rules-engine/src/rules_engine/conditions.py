"""The condition tree a rule evaluates over a :class:`FactSnapshot`.

Every node is a frozen dataclass — data, never code (CLAUDE.md: "A rule is
data, never code") — so a clinician-authored rule can round-trip through JSON
storage without ever holding a Python callable.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass

from rules_engine.facts import FactSnapshot, FactValue


class ConditionOp(enum.StrEnum):
    EQ = "eq"
    NE = "ne"
    LT = "lt"
    LTE = "lte"
    GT = "gt"
    GTE = "gte"
    IN = "in"


ConditionValue = FactValue | tuple[FactValue, ...]


@dataclass(frozen=True)
class Comparison:
    fact: str
    op: ConditionOp
    value: ConditionValue


@dataclass(frozen=True)
class AllOf:
    conditions: tuple[Condition, ...]


@dataclass(frozen=True)
class AnyOf:
    conditions: tuple[Condition, ...]


@dataclass(frozen=True)
class Not:
    condition: Condition


Condition = Comparison | AllOf | AnyOf | Not


class InvalidConditionError(ValueError):
    """An ordering operator (lt/lte/gt/gte) was applied to operands that don't
    support ordering (e.g. a CaptureState). This is a clinician-authoring
    error the rule builder should reject before it ever reaches this engine."""

    def __init__(self, op: ConditionOp, actual: object, expected: object) -> None:
        super().__init__(f"cannot apply {op.value} to {actual!r} and {expected!r}")


def evaluate_condition(condition: Condition, facts: FactSnapshot) -> bool:
    match condition:
        case Comparison(fact=path, op=op, value=expected):
            return _compare(facts.resolve(path), op, expected)
        case AllOf(conditions=conditions):
            return all(evaluate_condition(c, facts) for c in conditions)
        case AnyOf(conditions=conditions):
            return any(evaluate_condition(c, facts) for c in conditions)
        case Not(condition=inner):
            return not evaluate_condition(inner, facts)
        case _:  # pragma: no cover — Condition is exhaustive over these four types
            raise AssertionError("unreachable")


def _compare(actual: FactValue | None, op: ConditionOp, expected: ConditionValue) -> bool:
    # A fact the engine has no value for never satisfies a comparison — the
    # engine must not guess a missing value into matching or not matching.
    if actual is None:
        return False
    match op:
        case ConditionOp.EQ:
            return actual == expected
        case ConditionOp.NE:
            return actual != expected
        case ConditionOp.IN:
            if not isinstance(expected, tuple):
                raise InvalidConditionError(op, actual, expected)
            return actual in expected
        case ConditionOp.LT | ConditionOp.LTE | ConditionOp.GT | ConditionOp.GTE:
            if not isinstance(actual, int | float) or not isinstance(expected, int | float):
                raise InvalidConditionError(op, actual, expected)
            if op is ConditionOp.LT:
                return actual < expected
            if op is ConditionOp.LTE:
                return actual <= expected
            if op is ConditionOp.GT:
                return actual > expected
            return actual >= expected
        case _:  # pragma: no cover — ConditionOp is exhaustive over these seven values
            raise AssertionError("unreachable")
