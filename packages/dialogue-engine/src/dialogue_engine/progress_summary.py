"""PR-01: which end-of-day summary lines to speak, and with what variables.

Pure, deterministic, Layer-2-adjacent code (CLAUDE.md): this module decides
WHICH approved content keys apply to today's facts and what values fill
their declared variables. It never composes the wording itself (that is the
content library's job, resolved elsewhere) and never judges whether a
component's numbers are good or concerning (that is rules-engine/the
dashboard's job, out of scope here) — it only reports what already happened,
in the same spirit as ``checkin.classify_trend``'s "description only" rule.

Deliberately excludes check-in itself: the call the patient is *on* when this
speaks IS that day's check-in, so reporting on it here would be circular.
Mirrors ``reporting.components.ComponentDayFacts`` by value, not by import —
dialogue-engine stays a dependency-free leaf (see care-api's own pyproject
comment on why).
"""

from __future__ import annotations

from dataclasses import dataclass

MEDICATION_KEY = "progress.summary.medication"
ACTIVITY_KEY = "progress.summary.activity"
HYDRATION_KEY = "progress.summary.hydration"


@dataclass(frozen=True)
class ComponentSummary:
    scheduled: int
    completed: int


@dataclass(frozen=True)
class DailySummaryInput:
    #: None means nothing was scheduled that day for this component — never
    #: spoken as a fabricated "0 of 0" (CLAUDE.md: never guess a missing value).
    medication: ComponentSummary | None
    activity: ComponentSummary | None
    hydration: ComponentSummary | None


@dataclass(frozen=True)
class SummaryLine:
    content_key: str
    variables: dict[str, str]


def build_end_of_day_summary(
    facts: DailySummaryInput, *, activated_components: frozenset[str]
) -> tuple[SummaryLine, ...]:
    """One line per activated component that had something scheduled today.
    A component that isn't part of this patient's care plan, or had nothing
    scheduled, is silently skipped — never a fabricated line about it."""
    lines: list[SummaryLine] = []
    if "medication" in activated_components and facts.medication is not None:
        lines.append(
            SummaryLine(
                MEDICATION_KEY,
                {
                    "taken": str(facts.medication.completed),
                    "scheduled": str(facts.medication.scheduled),
                },
            )
        )
    if "activity" in activated_components and facts.activity is not None:
        lines.append(
            SummaryLine(
                ACTIVITY_KEY,
                {
                    "completed": str(facts.activity.completed),
                    "scheduled": str(facts.activity.scheduled),
                },
            )
        )
    if "hydration" in activated_components and facts.hydration is not None:
        lines.append(
            SummaryLine(
                HYDRATION_KEY,
                {
                    "completed": str(facts.hydration.completed),
                    "scheduled": str(facts.hydration.scheduled),
                },
            )
        )
    return tuple(lines)
