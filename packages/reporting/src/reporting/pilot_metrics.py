"""4.4: pure aggregation helpers behind the shadow-pilot instrumentation report.

Same discipline as ``scoring.py``/``trends.py`` — no I/O, no clock, no
randomness, no model — so every number in the pilot report is replayable from
the rows ``care_api.services.pilot_report`` already fetched. That service owns
the SQL (which rows count as "in the pilot window"); this module only turns
already-fetched counts and timestamps into rates and statistics, so those
choices stay independently testable without a database.
"""

from __future__ import annotations

import datetime
import itertools
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class RateMetric:
    numerator: int
    denominator: int
    #: None iff ``denominator == 0`` — nothing to compute, never a
    #: fabricated 0% (same convention as ``services.adherence.AdherenceResult``).
    rate: Decimal | None


def compute_rate(numerator: int, denominator: int) -> RateMetric:
    rate = Decimal(numerator) / Decimal(denominator) if denominator > 0 else None
    return RateMetric(numerator=numerator, denominator=denominator, rate=rate)


@dataclass(frozen=True)
class LatencyStats:
    count: int
    mean_minutes: Decimal | None
    median_minutes: Decimal | None
    min_minutes: Decimal | None
    max_minutes: Decimal | None


def latency_stats(samples: Sequence[Decimal]) -> LatencyStats:
    """Summary statistics over a list of already-computed minute deltas.

    ``None`` fields (not zeros) when ``samples`` is empty — an alert tier with
    no notifications yet has nothing to report, which is a different fact
    from "notified instantly"."""
    if not samples:
        return LatencyStats(
            count=0, mean_minutes=None, median_minutes=None, min_minutes=None, max_minutes=None
        )
    return LatencyStats(
        count=len(samples),
        mean_minutes=Decimal(str(statistics.fmean(float(s) for s in samples))),
        median_minutes=Decimal(str(statistics.median(samples))),
        min_minutes=min(samples),
        max_minutes=max(samples),
    )


def minutes_between(start: datetime.datetime, end: datetime.datetime) -> Decimal:
    """``end - start`` in minutes, as a ``Decimal`` — the unit every latency
    figure in the pilot report is expressed in."""
    return Decimal(str((end - start).total_seconds() / 60))


@dataclass(frozen=True)
class ReconstructionCheckResult:
    event_count: int
    first_event_at: datetime.datetime | None
    last_event_at: datetime.datetime | None
    #: True iff the events are non-empty and in non-decreasing ``occurred_at``
    #: order. Re-verifies ordering independently of trusting the query that
    #: produced ``events`` — this is the pass/fail the 4.4 reconstruction
    #: check reports per patient, not a re-implementation of reconstruction.
    ok: bool
    issues: tuple[str, ...]


def check_reconstruction(
    events: Sequence[tuple[str, datetime.datetime]],
) -> ReconstructionCheckResult:
    """``events`` is ``(event_type, occurred_at)`` pairs for one patient, in
    the order ``reconstruct_patient_history`` returned them."""
    issues: list[str] = []
    if not events:
        issues.append("no audit_log events found for this patient in the window")
    else:
        for previous, current in itertools.pairwise(events):
            if current[1] < previous[1]:
                issues.append(
                    f"out of order: {current[0]!r} at {current[1]} "
                    f"precedes {previous[0]!r} at {previous[1]}"
                )
                break

    timestamps = [occurred_at for _, occurred_at in events]
    return ReconstructionCheckResult(
        event_count=len(events),
        first_event_at=timestamps[0] if timestamps else None,
        last_event_at=timestamps[-1] if timestamps else None,
        ok=not issues,
        issues=tuple(issues),
    )
