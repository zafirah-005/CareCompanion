"""PR-01: which end-of-day summary lines get spoken, pure and DB-free."""

from __future__ import annotations

from dialogue_engine.progress_summary import (
    ACTIVITY_KEY,
    HYDRATION_KEY,
    MEDICATION_KEY,
    ComponentSummary,
    DailySummaryInput,
    build_end_of_day_summary,
)

_FULL = DailySummaryInput(
    medication=ComponentSummary(scheduled=2, completed=1),
    activity=ComponentSummary(scheduled=1, completed=1),
    hydration=ComponentSummary(scheduled=3, completed=2),
)


def test_all_activated_components_with_data_each_produce_one_line() -> None:
    lines = build_end_of_day_summary(
        _FULL, activated_components=frozenset({"medication", "activity", "hydration"})
    )
    assert [line.content_key for line in lines] == [MEDICATION_KEY, ACTIVITY_KEY, HYDRATION_KEY]
    assert lines[0].variables == {"taken": "1", "scheduled": "2"}
    assert lines[1].variables == {"completed": "1", "scheduled": "1"}
    assert lines[2].variables == {"completed": "2", "scheduled": "3"}


def test_component_not_activated_produces_no_line_even_with_data() -> None:
    lines = build_end_of_day_summary(_FULL, activated_components=frozenset({"medication"}))
    assert [line.content_key for line in lines] == [MEDICATION_KEY]


def test_component_with_nothing_scheduled_produces_no_line() -> None:
    facts = DailySummaryInput(medication=None, activity=None, hydration=None)
    lines = build_end_of_day_summary(
        facts, activated_components=frozenset({"medication", "activity", "hydration"})
    )
    assert lines == ()


def test_no_activated_components_produces_no_lines() -> None:
    lines = build_end_of_day_summary(_FULL, activated_components=frozenset())
    assert lines == ()
