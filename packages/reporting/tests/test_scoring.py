from decimal import Decimal

import pytest

from reporting.components import ComponentDayFacts, DailyComponentFacts
from reporting.scoring import DEFAULT_WEIGHTS, InvalidWeightsError, score_day

_FULL_DAY = DailyComponentFacts(
    medication=ComponentDayFacts(scheduled=2, completed=2),
    check_in=ComponentDayFacts(scheduled=1, completed=1),
    activity=ComponentDayFacts(scheduled=1, completed=1),
    hydration=ComponentDayFacts(scheduled=3, completed=3),
)


def test_all_components_present_scores_100() -> None:
    result = score_day(_FULL_DAY, DEFAULT_WEIGHTS)
    assert result.score == Decimal("100")
    for name in ("medication", "check_in", "activity", "hydration"):
        assert result.components[name].ratio == Decimal(1)
    assert result.weights_used == DEFAULT_WEIGHTS


def test_partial_completion_weights_each_component() -> None:
    facts = DailyComponentFacts(
        medication=ComponentDayFacts(scheduled=2, completed=1),  # 0.5
        check_in=ComponentDayFacts(scheduled=1, completed=1),  # 1.0
        activity=ComponentDayFacts(scheduled=1, completed=0),  # 0.0
        hydration=ComponentDayFacts(scheduled=2, completed=1),  # 0.5
    )
    result = score_day(facts, DEFAULT_WEIGHTS)
    # 0.40*0.5 + 0.30*1.0 + 0.15*0.0 + 0.15*0.5 = 0.575 -> 57.5
    assert result.score == Decimal("57.5")


def test_component_with_nothing_scheduled_is_excluded_not_zeroed() -> None:
    """A component with nothing scheduled contributes no ratio at all — its
    weight is redistributed across the components that did have something
    scheduled, rather than counting as a 0 against the patient."""
    facts = DailyComponentFacts(
        medication=ComponentDayFacts(scheduled=1, completed=1),  # 1.0
        check_in=ComponentDayFacts(scheduled=1, completed=1),  # 1.0
        activity=ComponentDayFacts(scheduled=0, completed=0),  # nothing scheduled
        hydration=ComponentDayFacts(scheduled=1, completed=1),  # 1.0
    )
    result = score_day(facts, DEFAULT_WEIGHTS)
    assert result.components["activity"].ratio is None
    assert result.components["activity"].contribution == Decimal(0)
    # Every present component was fully completed, so a fair renormalisation
    # still yields a perfect score, not something dragged down by the
    # component that had nothing to report.
    assert result.score == Decimal("100")


def test_nothing_scheduled_anywhere_scores_none_not_zero() -> None:
    empty = ComponentDayFacts(scheduled=0, completed=0)
    facts = DailyComponentFacts(medication=empty, check_in=empty, activity=empty, hydration=empty)
    result = score_day(facts, DEFAULT_WEIGHTS)
    assert result.score is None
    assert all(c.ratio is None and c.contribution == Decimal(0) for c in result.components.values())


def test_zero_weighted_component_never_counted_even_with_data() -> None:
    weights = {
        "medication": Decimal(1),
        "check_in": Decimal(0),
        "activity": Decimal(0),
        "hydration": Decimal(0),
    }
    facts = DailyComponentFacts(
        medication=ComponentDayFacts(scheduled=1, completed=0),  # 0.0
        check_in=ComponentDayFacts(scheduled=1, completed=1),  # 1.0, but weight 0
        activity=ComponentDayFacts(scheduled=0, completed=0),
        hydration=ComponentDayFacts(scheduled=0, completed=0),
    )
    result = score_day(facts, weights)
    assert result.score == Decimal(0)


def test_missing_weight_key_defaults_to_zero() -> None:
    result = score_day(_FULL_DAY, {"medication": Decimal(1)})
    assert result.weights_used["hydration"] == Decimal(0)
    assert result.components["hydration"].contribution == Decimal(0)


def test_unknown_component_in_weights_raises() -> None:
    with pytest.raises(InvalidWeightsError):
        score_day(_FULL_DAY, {"unknown_component": Decimal(1)})


def test_negative_weight_raises() -> None:
    with pytest.raises(InvalidWeightsError):
        score_day(_FULL_DAY, {"medication": Decimal(-1)})


def test_component_day_facts_ratio_none_when_nothing_scheduled() -> None:
    assert ComponentDayFacts(scheduled=0, completed=0).ratio is None


def test_component_day_facts_ratio_computed_when_scheduled() -> None:
    assert ComponentDayFacts(scheduled=4, completed=1).ratio == Decimal("0.25")
