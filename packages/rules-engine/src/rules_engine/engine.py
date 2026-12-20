"""The pure evaluation function: ``(facts, rules, now) -> alerts``.

No I/O, no clock, no randomness, no model — ``now`` is always a parameter,
never read from the system clock, which is what makes ``replay`` possible and
alerts auditable/replayable (CLAUDE.md, the rules-engine section).
"""

from __future__ import annotations

import datetime
from collections.abc import Sequence

from rules_engine.alerts import Alert
from rules_engine.conditions import evaluate_condition
from rules_engine.facts import FactSnapshot
from rules_engine.rules import RuleScopeKind, RuleVersion, Scope


def evaluate(
    facts: FactSnapshot, rule_versions: Sequence[RuleVersion], now: datetime.datetime
) -> tuple[Alert, ...]:
    """The live path: for each distinct rule_id, evaluate only the version in
    force at ``now`` (highest effective_from <= now, ties broken by version),
    and emit an alert for every one whose scope matches these facts and whose
    condition holds."""
    alerts = []
    for rule_version in _current_versions(rule_versions, now):
        alert = _evaluate_one(facts, rule_version, now)
        if alert is not None:
            alerts.append(alert)
    return tuple(alerts)


def replay(
    facts: FactSnapshot, rule_version: RuleVersion, as_of: datetime.datetime
) -> Alert | None:
    """Re-evaluate one specific historical fact snapshot against one specific,
    explicitly chosen rule version — for audit and dispute replay, where the
    point is to pick a version by hand rather than let "current at ``as_of``"
    selection choose it."""
    return _evaluate_one(facts, rule_version, as_of)


def _evaluate_one(
    facts: FactSnapshot, rule_version: RuleVersion, now: datetime.datetime
) -> Alert | None:
    if not _scope_matches(rule_version.scope, facts):
        return None
    if not evaluate_condition(rule_version.condition, facts):
        return None
    return Alert(
        rule_id=rule_version.rule_id,
        rule_version=rule_version.version,
        patient_id=facts.patient_id,
        severity=rule_version.severity,
        triggered_at=now,
        sla_due_at=now + datetime.timedelta(minutes=rule_version.sla_minutes),
        pathway=rule_version.pathway,
        hot=rule_version.hot,
        fact_snapshot=facts,
    )


def _scope_matches(scope: Scope, facts: FactSnapshot) -> bool:
    match scope.kind:
        case RuleScopeKind.GLOBAL:
            return True
        case RuleScopeKind.PATIENT:
            return scope.ref == facts.patient_id
        case RuleScopeKind.COHORT:
            return scope.ref in facts.cohort_ids
        case _:  # pragma: no cover — RuleScopeKind is exhaustive over these three values
            raise AssertionError("unreachable")


def _current_versions(
    rule_versions: Sequence[RuleVersion], now: datetime.datetime
) -> tuple[RuleVersion, ...]:
    latest_by_rule_id: dict[str, RuleVersion] = {}
    for candidate in rule_versions:
        if candidate.effective_from > now:
            continue
        incumbent = latest_by_rule_id.get(candidate.rule_id)
        if incumbent is None or _supersedes(candidate, incumbent):
            latest_by_rule_id[candidate.rule_id] = candidate
    return tuple(latest_by_rule_id.values())


def _supersedes(candidate: RuleVersion, incumbent: RuleVersion) -> bool:
    if candidate.effective_from != incumbent.effective_from:
        return candidate.effective_from > incumbent.effective_from
    return candidate.version > incumbent.version
