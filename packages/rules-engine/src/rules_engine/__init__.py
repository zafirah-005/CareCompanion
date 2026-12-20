"""rules-engine — Pure evaluation of clinician-authored rules over a typed
fact snapshot: ``(facts, rule_versions, now) -> alerts``.

No business logic beyond that evaluation. See docs/phases.md for the build
order and CLAUDE.md for the layer-3 boundary this package sits behind.
"""

from __future__ import annotations

from rules_engine.alerts import Alert
from rules_engine.conditions import (
    AllOf,
    AnyOf,
    Comparison,
    Condition,
    ConditionOp,
    InvalidConditionError,
    Not,
    evaluate_condition,
)
from rules_engine.engine import evaluate, replay
from rules_engine.facts import (
    AdherenceFact,
    CaptureState,
    ContactFact,
    FactSnapshot,
    FactValue,
    ProgressFact,
    SymptomFact,
    SymptomTrend,
    UnknownFactPathError,
    VitalFact,
    WindowedVital,
)
from rules_engine.rules import AlertSeverity, RuleScopeKind, RuleVersion, Scope

__version__ = "0.1.0"

__all__ = [
    "AdherenceFact",
    "Alert",
    "AlertSeverity",
    "AllOf",
    "AnyOf",
    "CaptureState",
    "Comparison",
    "Condition",
    "ConditionOp",
    "ContactFact",
    "FactSnapshot",
    "FactValue",
    "InvalidConditionError",
    "Not",
    "ProgressFact",
    "RuleScopeKind",
    "RuleVersion",
    "Scope",
    "SymptomFact",
    "SymptomTrend",
    "UnknownFactPathError",
    "VitalFact",
    "WindowedVital",
    "__version__",
    "evaluate",
    "evaluate_condition",
    "replay",
]
