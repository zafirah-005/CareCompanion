"""A rule version: the unit the engine evaluates. Mirrors
``care_api.db.enums.RuleScopeKind`` / ``AlertSeverity`` by value — see
``facts.py`` for why rules-engine never imports care-api.
"""

from __future__ import annotations

import datetime
import enum
import uuid
from dataclasses import dataclass

from rules_engine.conditions import Condition


class RuleScopeKind(enum.StrEnum):
    GLOBAL = "global"
    COHORT = "cohort"
    PATIENT = "patient"


class AlertSeverity(enum.StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    INFO = "info"


@dataclass(frozen=True)
class Scope:
    kind: RuleScopeKind
    #: patient_id or cohort_id; must be None for GLOBAL, set otherwise.
    ref: uuid.UUID | None


@dataclass(frozen=True)
class RuleVersion:
    rule_id: str
    version: int
    effective_from: datetime.datetime
    scope: Scope
    condition: Condition
    severity: AlertSeverity
    sla_minutes: int
    pathway: tuple[str, ...]
    #: True = red-flag rule evaluated synchronously mid-call, not just on the
    #: nightly/post-call pass. Metadata only — evaluate() doesn't branch on it;
    #: the caller decides which rules to check when.
    hot: bool
