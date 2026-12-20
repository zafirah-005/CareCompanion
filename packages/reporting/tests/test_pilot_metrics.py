"""4.4: unit tests for the pure aggregation helpers behind the pilot report."""

from __future__ import annotations

import datetime
from decimal import Decimal

from reporting.pilot_metrics import (
    check_reconstruction,
    compute_rate,
    latency_stats,
    minutes_between,
)

_T0 = datetime.datetime(2026, 9, 1, 9, 0, tzinfo=datetime.UTC)


def test_compute_rate_divides_numerator_by_denominator() -> None:
    result = compute_rate(3, 4)
    assert result.rate == Decimal("0.75")


def test_compute_rate_is_none_when_denominator_is_zero() -> None:
    result = compute_rate(0, 0)
    assert result.rate is None


def test_latency_stats_empty_is_all_none() -> None:
    stats = latency_stats([])
    assert stats.count == 0
    assert stats.mean_minutes is None
    assert stats.median_minutes is None


def test_latency_stats_computes_mean_median_min_max() -> None:
    stats = latency_stats([Decimal(10), Decimal(20), Decimal(30)])
    assert stats.count == 3
    assert stats.mean_minutes == Decimal("20")
    assert stats.median_minutes == Decimal("20")
    assert stats.min_minutes == Decimal(10)
    assert stats.max_minutes == Decimal(30)


def test_minutes_between_computes_a_positive_delta() -> None:
    later = _T0 + datetime.timedelta(minutes=15)
    assert minutes_between(_T0, later) == Decimal("15")


def test_check_reconstruction_empty_is_not_ok() -> None:
    result = check_reconstruction([])
    assert result.ok is False
    assert result.event_count == 0
    assert "no audit_log events" in result.issues[0]


def test_check_reconstruction_chronological_events_are_ok() -> None:
    events = [
        ("consent.granted", _T0),
        ("care_programme.activated", _T0 + datetime.timedelta(hours=1)),
        ("alert.triggered", _T0 + datetime.timedelta(hours=2)),
    ]
    result = check_reconstruction(events)
    assert result.ok is True
    assert result.issues == ()
    assert result.event_count == 3
    assert result.first_event_at == _T0
    assert result.last_event_at == _T0 + datetime.timedelta(hours=2)


def test_check_reconstruction_flags_out_of_order_events() -> None:
    events = [
        ("consent.granted", _T0 + datetime.timedelta(hours=2)),
        ("care_programme.activated", _T0),
    ]
    result = check_reconstruction(events)
    assert result.ok is False
    assert "out of order" in result.issues[0]
