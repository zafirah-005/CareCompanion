"""Typed fact snapshot the rules engine evaluates conditions against.

Mirrors ``care_api.db.enums.CaptureState`` / ``SymptomTrend`` by *value*, not by
import — same reasoning as ``dialogue_engine.state.CaptureState``: rules-engine
is a standalone deployable unit and must not depend on care-api's DB layer.
"""

from __future__ import annotations

import datetime
import enum
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field


class CaptureState(enum.StrEnum):
    """CV-10: a fact is never silently defaulted. Missing is its own state."""

    VALUE = "value"
    REFUSED = "refused"
    NOT_CAPTURED = "not_captured"


class SymptomTrend(enum.StrEnum):
    IMPROVED = "improved"
    UNCHANGED = "unchanged"
    WORSENED = "worsened"
    NEW = "new"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class SymptomFact:
    capture: CaptureState
    severity: int | None  # 0-10; None unless capture is VALUE
    trend: SymptomTrend
    #: Consecutive prior days this symptom's trend was WORSENED. 0 if not worsening.
    worsening_day_count: int


@dataclass(frozen=True)
class WindowedVital:
    """Aggregate over a caller-defined trailing window (e.g. 3-day, 7-day)."""

    min: float | None
    max: float | None
    avg: float | None
    count: int


@dataclass(frozen=True)
class VitalFact:
    capture: CaptureState
    latest_value: float | None  # None unless capture is VALUE
    window: WindowedVital


@dataclass(frozen=True)
class AdherenceFact:
    taken_streak_days: int
    missed_count_7d: int
    missed_count_30d: int


@dataclass(frozen=True)
class ContactFact:
    #: Consecutive call attempts ending no_answer/unreachable/busy, most recent first.
    consecutive_failures: int


@dataclass(frozen=True)
class ProgressFact:
    latest_score: float | None
    trend_7d: float | None
    trend_30d: float | None


FactValue = int | float | str | bool | CaptureState | SymptomTrend


@dataclass(frozen=True)
class FactSnapshot:
    patient_id: uuid.UUID
    cohort_ids: frozenset[uuid.UUID]
    as_of: datetime.datetime
    symptoms: Mapping[str, SymptomFact] = field(default_factory=dict)
    vitals: Mapping[str, VitalFact] = field(default_factory=dict)
    adherence: AdherenceFact = field(default_factory=lambda: AdherenceFact(0, 0, 0))
    contact: ContactFact = field(default_factory=lambda: ContactFact(0))
    progress: ProgressFact = field(default_factory=lambda: ProgressFact(None, None, None))

    def resolve(self, path: str) -> FactValue | None:
        """Look up a dotted fact path. Unknown symptom/vital keys resolve to the
        honest "no data" answer for that field (NOT_CAPTURED / 0 / None) rather
        than raising — a rule referencing a symptom this patient was never asked
        about is a valid rule, just one that currently can't fire.
        """
        segments = tuple(path.split("."))
        match segments:
            case ("symptoms", key, "capture"):
                symptom = self.symptoms.get(key)
                return symptom.capture if symptom is not None else CaptureState.NOT_CAPTURED
            case ("symptoms", key, "severity"):
                symptom = self.symptoms.get(key)
                return symptom.severity if symptom is not None else None
            case ("symptoms", key, "trend"):
                symptom = self.symptoms.get(key)
                return symptom.trend if symptom is not None else None
            case ("symptoms", key, "worsening_day_count"):
                symptom = self.symptoms.get(key)
                return symptom.worsening_day_count if symptom is not None else 0
            case ("vitals", key, "capture"):
                vital = self.vitals.get(key)
                return vital.capture if vital is not None else CaptureState.NOT_CAPTURED
            case ("vitals", key, "latest_value"):
                vital = self.vitals.get(key)
                return vital.latest_value if vital is not None else None
            case ("vitals", key, "window_min"):
                vital = self.vitals.get(key)
                return vital.window.min if vital is not None else None
            case ("vitals", key, "window_max"):
                vital = self.vitals.get(key)
                return vital.window.max if vital is not None else None
            case ("vitals", key, "window_avg"):
                vital = self.vitals.get(key)
                return vital.window.avg if vital is not None else None
            case ("vitals", key, "window_count"):
                vital = self.vitals.get(key)
                return vital.window.count if vital is not None else 0
            case ("adherence", "taken_streak_days"):
                return self.adherence.taken_streak_days
            case ("adherence", "missed_count_7d"):
                return self.adherence.missed_count_7d
            case ("adherence", "missed_count_30d"):
                return self.adherence.missed_count_30d
            case ("contact", "consecutive_failures"):
                return self.contact.consecutive_failures
            case ("progress", "latest_score"):
                return self.progress.latest_score
            case ("progress", "trend_7d"):
                return self.progress.trend_7d
            case ("progress", "trend_30d"):
                return self.progress.trend_30d
            case _:
                raise UnknownFactPathError(path)


class UnknownFactPathError(ValueError):
    """A rule's condition names a fact path the engine has no field for. This is
    a clinician-authoring error, not a data-absence one — see ``resolve``'s
    docstring for the distinction."""

    def __init__(self, path: str) -> None:
        super().__init__(f"no such fact path: {path!r}")
