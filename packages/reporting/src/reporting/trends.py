"""PR-01: comparing a patient's recent Care Progress scores over a trailing
window — the 7-day trend view, the 30-day recovery journey, and the
``rules_engine.facts.ProgressFact.trend_7d``/``trend_30d`` fact paths all
share this one implementation. Pure — no I/O, no clock; the caller supplies
whatever scores it already read.

``compute_trend``'s definition (latest day vs. the average of the rest of the
window) is this module's own considered, documented choice — docs/architecture
.md specifies only that a historical score must be explainable, not a trend
formula.
"""

from __future__ import annotations

import datetime
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

Direction = Literal["improving", "declining", "stable"]

#: A swing of one point or less counts as noise, not a real change — this
#: module's own considered, documented choice, not a clinical threshold
#: (CLAUDE.md: severity/threshold logic belongs in rules-engine as data; this
#: is display-only labelling of an already-computed number, same footing as
#: ``care_api.services.dashboard``'s severity ordering).
_STABLE_EPSILON = Decimal("1")


@dataclass(frozen=True)
class TrendResult:
    #: The most recent score in the window, or None if there is no data at all.
    latest: Decimal | None
    #: The average of the window EXCLUDING the latest day — the "before" the
    #: latest day is compared against. None if the window has fewer than 2 days.
    baseline: Decimal | None
    delta: Decimal | None
    direction: Direction | None


def compute_trend(
    scores_oldest_first: Sequence[tuple[datetime.date, Decimal]], *, window_days: int
) -> TrendResult:
    """``scores_oldest_first`` is whatever ``care_progress_daily`` rows the
    caller already read for this patient, oldest first, deduplicated to one
    per date (missing days — where ``score_day`` returned ``None`` and no row
    was written — are simply absent, never backfilled)."""
    if not scores_oldest_first:
        return TrendResult(latest=None, baseline=None, delta=None, direction=None)

    window = scores_oldest_first[-window_days:]
    _, latest_score = window[-1]
    earlier = window[:-1]
    if not earlier:
        return TrendResult(latest=latest_score, baseline=None, delta=None, direction=None)

    baseline = sum((score for _, score in earlier), Decimal(0)) / Decimal(len(earlier))
    delta = latest_score - baseline
    if abs(delta) <= _STABLE_EPSILON:
        direction: Direction = "stable"
    elif delta > 0:
        direction = "improving"
    else:
        direction = "declining"
    return TrendResult(latest=latest_score, baseline=baseline, delta=delta, direction=direction)
