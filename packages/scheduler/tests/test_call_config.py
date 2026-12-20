from __future__ import annotations

import datetime
from zoneinfo import ZoneInfo

import pytest

from scheduler.call_config import (
    InvalidCallConfigError,
    TimeRange,
    active_dnd_window,
    next_local_occurrence,
    parse_call_config,
    window_end_for,
)

_KOLKATA = ZoneInfo("Asia/Kolkata")

_VALID_RAW = {
    "timezone": "Asia/Kolkata",
    "call_window": {"start": "08:00", "end": "20:00"},
    "check_in_times": ["18:00", "09:00"],
    "dnd_windows": [{"start": "13:00", "end": "14:00"}],
    "retry": {"max_attempts": 3, "retry_delay_minutes": 30},
}


def test_parses_a_well_formed_config() -> None:
    config = parse_call_config(_VALID_RAW)
    assert config.timezone == _KOLKATA
    assert config.call_window == TimeRange(datetime.time(8, 0), datetime.time(20, 0))
    # check-in times come back sorted, not in input order
    assert config.check_in_times == (datetime.time(9, 0), datetime.time(18, 0))
    assert config.retry.max_attempts == 3
    assert config.retry.retry_delay == datetime.timedelta(minutes=30)


def test_defaults_timezone_and_retry_when_omitted() -> None:
    raw = {
        "call_window": {"start": "08:00", "end": "20:00"},
        "check_in_times": ["09:00"],
    }
    config = parse_call_config(raw)
    assert config.timezone == _KOLKATA
    assert config.retry.max_attempts == 3
    assert config.retry.retry_delay == datetime.timedelta(minutes=30)
    assert config.dnd_windows == ()


def test_missing_call_window_is_rejected() -> None:
    with pytest.raises(InvalidCallConfigError):
        parse_call_config({"check_in_times": ["09:00"]})


def test_missing_check_in_times_is_rejected() -> None:
    with pytest.raises(InvalidCallConfigError):
        parse_call_config({"call_window": {"start": "08:00", "end": "20:00"}})


def test_empty_check_in_times_is_rejected() -> None:
    with pytest.raises(InvalidCallConfigError):
        parse_call_config({"call_window": {"start": "08:00", "end": "20:00"}, "check_in_times": []})


def test_check_in_time_outside_call_window_is_rejected() -> None:
    with pytest.raises(InvalidCallConfigError):
        parse_call_config(
            {"call_window": {"start": "08:00", "end": "20:00"}, "check_in_times": ["21:00"]}
        )


def test_range_start_must_precede_end() -> None:
    with pytest.raises(InvalidCallConfigError):
        parse_call_config(
            {"call_window": {"start": "20:00", "end": "08:00"}, "check_in_times": ["09:00"]}
        )


def test_malformed_time_string_is_wrapped_as_invalid_call_config() -> None:
    """A bad ``time.fromisoformat`` value raises ``ValueError`` deep inside
    parsing — the outer handler wraps it rather than letting a raw
    ``ValueError`` escape to the caller."""
    with pytest.raises(InvalidCallConfigError):
        parse_call_config(
            {"call_window": {"start": "08:00", "end": "20:00"}, "check_in_times": ["not-a-time"]}
        )


def test_check_in_times_must_be_a_list() -> None:
    with pytest.raises(InvalidCallConfigError):
        parse_call_config(
            {"call_window": {"start": "08:00", "end": "20:00"}, "check_in_times": "09:00"}
        )


def test_check_in_time_must_be_a_string() -> None:
    with pytest.raises(InvalidCallConfigError):
        parse_call_config(
            {"call_window": {"start": "08:00", "end": "20:00"}, "check_in_times": [900]}
        )


def test_call_window_must_be_a_start_end_mapping() -> None:
    with pytest.raises(InvalidCallConfigError):
        parse_call_config({"call_window": "all day", "check_in_times": ["09:00"]})


def test_active_dnd_window_finds_the_covering_range() -> None:
    config = parse_call_config(_VALID_RAW)
    assert active_dnd_window(config, datetime.time(13, 30)) is not None
    assert active_dnd_window(config, datetime.time(15, 0)) is None


def test_window_end_for_combines_date_and_configured_end_time() -> None:
    config = parse_call_config(_VALID_RAW)
    end = window_end_for(config, datetime.date(2026, 9, 10))
    assert end == datetime.datetime(2026, 9, 10, 20, 0, tzinfo=_KOLKATA)


def test_next_local_occurrence_same_day_when_still_ahead() -> None:
    after = datetime.datetime(2026, 9, 10, 7, 0, tzinfo=_KOLKATA)
    result = next_local_occurrence(after=after, local_time=datetime.time(9, 0), tz=_KOLKATA)
    assert result == datetime.datetime(2026, 9, 10, 9, 0, tzinfo=_KOLKATA)


def test_next_local_occurrence_rolls_to_tomorrow_when_already_past() -> None:
    after = datetime.datetime(2026, 9, 10, 10, 0, tzinfo=_KOLKATA)
    result = next_local_occurrence(after=after, local_time=datetime.time(9, 0), tz=_KOLKATA)
    assert result == datetime.datetime(2026, 9, 11, 9, 0, tzinfo=_KOLKATA)
