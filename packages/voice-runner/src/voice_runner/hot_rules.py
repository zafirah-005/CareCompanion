"""ES-03: the in-call red-flag check — rules flagged ``hot`` evaluate
synchronously the moment a symptom-severity slot is written, not just in the
post-call pass.

Only the symptom just reported is known live: trend and worsening-day-count
need history this processor doesn't fetch mid-call, so they are always
``UNKNOWN`` / ``0`` here — never guessed from nothing (CLAUDE.md). A hot rule
whose condition needs those facts simply cannot fire from this path; only a
severity-threshold hot rule (e.g. CLAUDE.md's own
``breathlessness-worsening`` example) can.
"""

from __future__ import annotations

import datetime
import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

import rules_engine
from care_api.services.rules import ApplicableRuleVersion, evaluate_rules
from rules_engine.facts import CaptureState, FactSnapshot, SymptomFact, SymptomTrend

_SYMPTOM_SEVERITY_PREFIX = "symptom."
_SYMPTOM_SEVERITY_SUFFIX = ".severity"


def symptom_from_severity_node_id(node_id: str) -> str | None:
    """The inverse of ``dialogue_engine.checkin.severity_node_id`` — kept
    here rather than imported, since dialogue-engine must not depend on
    anything and this is a one-line string check, not shared logic."""
    if node_id.startswith(_SYMPTOM_SEVERITY_PREFIX) and node_id.endswith(_SYMPTOM_SEVERITY_SUFFIX):
        symptom = node_id[len(_SYMPTOM_SEVERITY_PREFIX) : -len(_SYMPTOM_SEVERITY_SUFFIX)]
        return symptom or None
    return None


@dataclass(frozen=True)
class HotCheckResult:
    alert: rules_engine.Alert
    rule_version: ApplicableRuleVersion


def check_hot_rules_on_symptom(
    session: Session,
    *,
    patient_id: uuid.UUID,
    symptom: str,
    severity: int,
    now: datetime.datetime,
) -> HotCheckResult | None:
    """Evaluate every rule in scope for this patient against a one-symptom
    snapshot, and return the first ``hot`` alert, if any. Only ever called
    with a severity that was actually captured (CaptureState.VALUE) — a
    refused or not-captured answer has nothing to evaluate."""
    facts = FactSnapshot(
        patient_id=patient_id,
        cohort_ids=frozenset(),
        as_of=now,
        symptoms={
            symptom: SymptomFact(
                capture=CaptureState.VALUE,
                severity=severity,
                trend=SymptomTrend.UNKNOWN,
                worsening_day_count=0,
            )
        },
    )
    for alert, rule_version in evaluate_rules(session, facts=facts, now=now):
        if alert.hot:
            return HotCheckResult(alert=alert, rule_version=rule_version)
    return None


def severity_from_normalised_value(value: object) -> int | None:
    """A whole-number severity, or None if the payload is not one — mirrors
    ``dialogue_engine.checkin._as_severity`` (kept as a local copy, not an
    import, for the same reason ``checkin.py`` and ``vitals.py`` each keep
    their own rather than sharing one: no cross-module coupling for a
    one-line check). ``bool`` is excluded even though it's an ``int``
    subclass — a yes/no must never read as a severity of 0 or 1."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None
