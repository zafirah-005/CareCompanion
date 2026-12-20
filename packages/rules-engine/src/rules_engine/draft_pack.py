"""The DRAFT red-flag rule pack — **draft, needs clinician sign-off**.

Every rule here is data in the engine's own condition format (a rule is data,
never code), so the dashboard's rule builder can load and edit it. Nothing in
this module decides anything: it is a list of starting-point rules for a
clinician to review, change or delete.

The thresholds, severities, response times and who-to-notify lists are
placeholders drafted from general post-discharge red-flag conventions. They are
**not** from a cited guideline and **not** clinical advice; a clinician must
replace them before any real use. Every key starts with ``draft-``, which is
what makes an alert's reason say "Draft rule, needs clinician sign-off."

Symptom severities are the 0-10 answers the check-in call collects (today the
call script asks only about pain and breathlessness; the other symptoms here
fire only once the care plan asks them). ``temperature_c`` is a temperature
reading in degrees Celsius.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class DraftRuleSpec:
    rule_key: str
    condition: dict[str, Any]
    severity: str  # critical | high | medium | info (rules_engine.AlertSeverity values)
    sla_minutes: int
    pathway: tuple[str, ...]


def _compare(fact: str, op: str, value: float) -> dict[str, Any]:
    return {"kind": "comparison", "fact": fact, "op": op, "value": value}


def _severity_at_least(symptom: str, level: int) -> dict[str, Any]:
    return _compare(f"symptoms.{symptom}.severity", "gte", level)


def _severity_between(symptom: str, low: int, high: int) -> dict[str, Any]:
    return {
        "kind": "all_of",
        "conditions": [
            _compare(f"symptoms.{symptom}.severity", "gte", low),
            _compare(f"symptoms.{symptom}.severity", "lte", high),
        ],
    }


_BOTH = ("caregiver", "treating_doctor")
_DOCTOR = ("treating_doctor",)

DRAFT_RULES: tuple[DraftRuleSpec, ...] = (
    # --- pain
    DraftRuleSpec("draft-pain-8-or-more", _severity_at_least("pain", 8), "high", 30, _BOTH),
    DraftRuleSpec("draft-pain-5-to-7", _severity_between("pain", 5, 7), "medium", 240, _DOCTOR),
    # --- breathlessness
    DraftRuleSpec(
        "draft-breathlessness-8-or-more",
        _severity_at_least("breathlessness", 8),
        "critical",
        15,
        _BOTH,
    ),
    DraftRuleSpec(
        "draft-breathlessness-5-to-7",
        _severity_between("breathlessness", 5, 7),
        "high",
        30,
        _BOTH,
    ),
    DraftRuleSpec(
        "draft-breathlessness-worse-two-calls-in-a-row",
        _compare("symptoms.breathlessness.worsening_day_count", "gte", 2),
        "medium",
        240,
        _DOCTOR,
    ),
    # --- fever (temperature in degrees Celsius)
    DraftRuleSpec(
        "draft-fever-38c-or-more",
        _compare("vitals.temperature_c.latest_value", "gte", 38.0),
        "high",
        60,
        _BOTH,
    ),
    # --- chest pain: any reported chest pain
    DraftRuleSpec(
        "draft-chest-pain-any", _severity_at_least("chest_pain", 1), "critical", 15, _BOTH
    ),
    # --- bleeding
    DraftRuleSpec("draft-bleeding-5-or-more", _severity_at_least("bleeding", 5), "high", 30, _BOTH),
    DraftRuleSpec(
        "draft-bleeding-1-to-4", _severity_between("bleeding", 1, 4), "medium", 240, _DOCTOR
    ),
    # --- swelling
    DraftRuleSpec(
        "draft-swelling-5-or-more", _severity_at_least("swelling", 5), "medium", 240, _DOCTOR
    ),
    # --- dizziness
    DraftRuleSpec(
        "draft-dizziness-7-or-more", _severity_at_least("dizziness", 7), "high", 60, _BOTH
    ),
    DraftRuleSpec(
        "draft-dizziness-4-to-6", _severity_between("dizziness", 4, 6), "medium", 240, _DOCTOR
    ),
    # --- missed medication, doses missed in the last 7 days
    DraftRuleSpec(
        "draft-missed-doses-2-to-3-in-7-days",
        {
            "kind": "all_of",
            "conditions": [
                _compare("adherence.missed_count_7d", "gte", 2),
                _compare("adherence.missed_count_7d", "lte", 3),
            ],
        },
        "medium",
        240,
        _DOCTOR,
    ),
    DraftRuleSpec(
        "draft-missed-doses-4-or-more-in-7-days",
        _compare("adherence.missed_count_7d", "gte", 4),
        "high",
        60,
        _BOTH,
    ),
)
