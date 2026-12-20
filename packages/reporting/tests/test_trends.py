import datetime
from decimal import Decimal

from reporting.trends import compute_trend

_D0 = datetime.date(2026, 9, 1)


def _dates(n: int) -> list[datetime.date]:
    return [_D0 + datetime.timedelta(days=i) for i in range(n)]


def test_no_scores_at_all() -> None:
    result = compute_trend([], window_days=7)
    assert result == compute_trend([], window_days=7)
    assert result.latest is None
    assert result.baseline is None
    assert result.direction is None


def test_single_score_has_no_baseline_yet() -> None:
    result = compute_trend([(_D0, Decimal(80))], window_days=7)
    assert result.latest == Decimal(80)
    assert result.baseline is None
    assert result.direction is None


def test_improving_trend() -> None:
    dates = _dates(3)
    scores = [(dates[0], Decimal(60)), (dates[1], Decimal(65)), (dates[2], Decimal(90))]
    result = compute_trend(scores, window_days=7)
    assert result.latest == Decimal(90)
    assert result.baseline == Decimal("62.5")
    assert result.delta == Decimal("27.5")
    assert result.direction == "improving"


def test_declining_trend() -> None:
    dates = _dates(3)
    scores = [(dates[0], Decimal(90)), (dates[1], Decimal(85)), (dates[2], Decimal(60))]
    result = compute_trend(scores, window_days=7)
    assert result.direction == "declining"


def test_stable_within_epsilon() -> None:
    dates = _dates(2)
    scores = [(dates[0], Decimal(80)), (dates[1], Decimal("80.5"))]
    result = compute_trend(scores, window_days=7)
    assert result.direction == "stable"


def test_window_days_truncates_to_most_recent() -> None:
    dates = _dates(10)
    # First two scores would drag the baseline down a lot if included —
    # window_days=3 must exclude them.
    scores = [(d, Decimal(0)) for d in dates[:2]] + [
        (dates[2], Decimal(50)),
        (dates[3], Decimal(50)),
        (dates[4], Decimal(50)),
    ]
    result = compute_trend(scores, window_days=3)
    assert result.baseline == Decimal(50)
    assert result.direction == "stable"
