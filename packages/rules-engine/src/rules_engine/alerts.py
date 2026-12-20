"""The output of evaluation. Frozen and self-explanatory — CLAUDE.md: "Every
alert stores the rule_id, rule_version and the fact snapshot that produced
it," so an alert can be explained or replayed months later without touching
anything but this record.
"""

from __future__ import annotations

import datetime
import uuid
from dataclasses import dataclass

from rules_engine.facts import FactSnapshot
from rules_engine.rules import AlertSeverity


@dataclass(frozen=True)
class Alert:
    rule_id: str
    rule_version: int
    patient_id: uuid.UUID
    severity: AlertSeverity
    triggered_at: datetime.datetime
    sla_due_at: datetime.datetime
    pathway: tuple[str, ...]
    hot: bool
    fact_snapshot: FactSnapshot
