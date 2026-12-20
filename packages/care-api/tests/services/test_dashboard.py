"""Phase 4 §3: unit tests for the pure ranking function in services/dashboard.py
that backs the priority list. No DB needed — hand-built ``Alert`` instances
(never persisted, never added to a session) exercise the real function.

CLAUDE.md's layer 2/3 boundary: ``_priority_sort_key`` only orders alerts the
rules engine already decided to raise. The matching guarantee for the reason
text (pure formatting, never a re-check) is tested with ``explain_alert`` in
packages/rules-engine/tests/test_explain.py.
"""

from __future__ import annotations

import datetime
import uuid

from care_api.db.enums import AlertSeverity, AlertState
from care_api.db.models import Alert
from care_api.services.dashboard import _priority_sort_key

_NOW = datetime.datetime(2030, 1, 1, 12, 0, tzinfo=datetime.UTC)


def _alert(
    *,
    severity: AlertSeverity = AlertSeverity.MEDIUM,
    sla_due_at: datetime.datetime = _NOW + datetime.timedelta(minutes=30),
    created_at: datetime.datetime = _NOW - datetime.timedelta(hours=1),
    fact_snapshot: dict[str, object] | None = None,
) -> Alert:
    """A plain, unpersisted ``Alert`` instance — constructing one doesn't
    touch the database, it's just a normal Python object with these mapped
    attributes set."""
    return Alert(
        id=uuid.uuid4(),
        patient_id=uuid.uuid4(),
        rule_version_id=uuid.uuid4(),
        severity=severity,
        state=AlertState.OPEN,
        fact_snapshot=fact_snapshot or {},
        sla_due_at=sla_due_at,
        created_at=created_at,
    )


# --------------------------------------------------------------------------- #
# _priority_sort_key
# --------------------------------------------------------------------------- #


def test_priority_sort_key_ranks_critical_above_high() -> None:
    critical_key = _priority_sort_key([(_alert(severity=AlertSeverity.CRITICAL), "r")], now=_NOW)
    high_key = _priority_sort_key([(_alert(severity=AlertSeverity.HIGH), "r")], now=_NOW)

    assert critical_key > high_key


def _one(sla_due_at: datetime.datetime) -> list[tuple[Alert, str]]:
    """A single-alert group at HIGH severity — the fixed severity most of
    these tiebreak tests hold constant while varying ``sla_due_at``."""
    return [(_alert(severity=AlertSeverity.HIGH, sla_due_at=sla_due_at), "r")]


def test_priority_sort_key_ranks_sla_breached_above_same_severity_not_breached() -> None:
    breached = _priority_sort_key(_one(_NOW - datetime.timedelta(minutes=5)), now=_NOW)
    not_breached = _priority_sort_key(_one(_NOW + datetime.timedelta(minutes=5)), now=_NOW)

    assert breached > not_breached


def test_priority_sort_key_tiebreaks_by_soonest_breach() -> None:
    """Same severity, neither breached yet: the one closer to its SLA
    deadline must rank as more urgent."""
    soon = _priority_sort_key(_one(_NOW + datetime.timedelta(minutes=5)), now=_NOW)
    later = _priority_sort_key(_one(_NOW + datetime.timedelta(minutes=90)), now=_NOW)

    assert soon > later


def test_priority_sort_key_tiebreaks_by_more_overdue_when_both_breached() -> None:
    """Same severity, both already breached: the more overdue one is more
    urgent."""
    very_overdue = _priority_sort_key(_one(_NOW - datetime.timedelta(hours=3)), now=_NOW)
    barely_overdue = _priority_sort_key(_one(_NOW - datetime.timedelta(minutes=1)), now=_NOW)

    assert very_overdue > barely_overdue


def test_priority_sort_key_tiebreaks_by_open_alert_count() -> None:
    same_sla = _NOW + datetime.timedelta(minutes=30)
    two_alerts = _priority_sort_key(
        [
            (_alert(severity=AlertSeverity.HIGH, sla_due_at=same_sla), "r1"),
            (_alert(severity=AlertSeverity.HIGH, sla_due_at=same_sla), "r2"),
        ],
        now=_NOW,
    )
    one_alert = _priority_sort_key(
        [(_alert(severity=AlertSeverity.HIGH, sla_due_at=same_sla), "r1")], now=_NOW
    )

    assert two_alerts > one_alert


def test_priority_sort_key_uses_highest_severity_among_a_patients_alerts() -> None:
    mixed = _priority_sort_key(
        [
            (_alert(severity=AlertSeverity.INFO), "r1"),
            (_alert(severity=AlertSeverity.CRITICAL), "r2"),
        ],
        now=_NOW,
    )
    only_high = _priority_sort_key([(_alert(severity=AlertSeverity.HIGH), "r")], now=_NOW)

    assert mixed[0] == 3  # CRITICAL's rank, not INFO's
    assert mixed > only_high
