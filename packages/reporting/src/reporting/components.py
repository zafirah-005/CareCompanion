"""PR-01: the typed input to :func:`reporting.scoring.score_day` — one day's
raw scheduled/completed counts for each of the four scored components.

Mirrors ``care_api.services.adherence.AdherenceResult``'s own rule: a
component with nothing scheduled that day has no ratio at all (``None``),
never a fabricated 0% (CLAUDE.md: never guess a missing value). Gathering
these counts from the database is care-api's job (``services/progress.py``)
— this module is pure data, no I/O, no clock, same discipline as
``rules_engine.facts``.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class ComponentDayFacts:
    scheduled: int
    completed: int

    @property
    def ratio(self) -> Decimal | None:
        if self.scheduled <= 0:
            return None
        return Decimal(self.completed) / Decimal(self.scheduled)


@dataclass(frozen=True)
class DailyComponentFacts:
    medication: ComponentDayFacts
    check_in: ComponentDayFacts
    activity: ComponentDayFacts
    hydration: ComponentDayFacts

    def ratios(self) -> dict[str, Decimal | None]:
        return {
            "medication": self.medication.ratio,
            "check_in": self.check_in.ratio,
            "activity": self.activity.ratio,
            "hydration": self.hydration.ratio,
        }
