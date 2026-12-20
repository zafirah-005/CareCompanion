"""ON-05: parsing ``care_programmes.call_config`` (call windows, check-in
times, retry rules, DND hours) into a typed shape, plus the pure time-window
arithmetic the scheduling workflow needs. No I/O, no clock reads — every
function here takes ``now``/``after`` as a parameter, same discipline as
``rules_engine`` and ``notifier.escalation``, so it stays unit-testable and
replayable.

Expected ``call_config`` JSON shape (all times are local, in ``timezone``)::

    {
      "timezone": "Asia/Kolkata",
      "call_window": {"start": "08:00", "end": "20:00"},
      "check_in_times": ["09:00", "18:00"],
      "dnd_windows": [{"start": "13:00", "end": "14:00"}],
      "max_attempts": 3,
      "retry_delay_minutes": 30
    }
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from zoneinfo import ZoneInfo


class InvalidCallConfigError(ValueError):
    """``call_config`` is missing a required key or has a malformed value.

    Raised at parse time rather than left to fail deep inside the workflow —
    a clinician-authoring error should surface clearly, not as a stack trace
    mid-schedule."""


@dataclass(frozen=True)
class TimeRange:
    start: datetime.time
    end: datetime.time

    def __post_init__(self) -> None:
        if self.start >= self.end:
            raise InvalidCallConfigError(
                f"range start {self.start} must be before end {self.end} "
                "(overnight ranges are not supported)"
            )

    def contains(self, t: datetime.time) -> bool:
        return self.start <= t < self.end


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int
    retry_delay: datetime.timedelta


@dataclass(frozen=True)
class CallWindowConfig:
    timezone: ZoneInfo
    call_window: TimeRange
    check_in_times: tuple[datetime.time, ...]
    dnd_windows: tuple[TimeRange, ...]
    retry: RetryPolicy


def parse_call_config(raw: dict[str, object]) -> CallWindowConfig:
    try:
        tz = ZoneInfo(str(raw.get("timezone", "Asia/Kolkata")))
        call_window = _parse_range(_require(raw, "call_window"))
        check_in_times = tuple(sorted(_parse_time(v) for v in _require_list(raw, "check_in_times")))
        dnd_windows_raw = raw.get("dnd_windows", [])
        assert isinstance(dnd_windows_raw, list)
        dnd_windows = tuple(_parse_range(v) for v in dnd_windows_raw)
        retry_raw = raw.get("retry", {})
        assert isinstance(retry_raw, dict)
        retry = RetryPolicy(
            max_attempts=int(retry_raw.get("max_attempts", 3)),
            retry_delay=datetime.timedelta(minutes=int(retry_raw.get("retry_delay_minutes", 30))),
        )
    except InvalidCallConfigError:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise InvalidCallConfigError(f"malformed call_config: {exc}") from exc

    if not check_in_times:
        raise InvalidCallConfigError("check_in_times must have at least one entry")
    for check_in in check_in_times:
        if not call_window.contains(check_in):
            raise InvalidCallConfigError(
                f"check-in time {check_in} falls outside call_window {call_window}"
            )
    return CallWindowConfig(
        timezone=tz,
        call_window=call_window,
        check_in_times=check_in_times,
        dnd_windows=dnd_windows,
        retry=retry,
    )


def active_dnd_window(config: CallWindowConfig, local_time: datetime.time) -> TimeRange | None:
    """The DND window covering ``local_time``, if any."""
    for window in config.dnd_windows:
        if window.contains(local_time):
            return window
    return None


def window_end_for(config: CallWindowConfig, local_date: datetime.date) -> datetime.datetime:
    """The instant (tz-aware) the call window closes on ``local_date``."""
    return datetime.datetime.combine(local_date, config.call_window.end, tzinfo=config.timezone)


def next_local_occurrence(
    *, after: datetime.datetime, local_time: datetime.time, tz: ZoneInfo
) -> datetime.datetime:
    """The next tz-aware instant at ``local_time`` that is strictly after
    ``after``. Deterministic given its inputs — no clock read."""
    after_local = after.astimezone(tz)
    candidate = datetime.datetime.combine(after_local.date(), local_time, tzinfo=tz)
    if candidate <= after_local:
        candidate = datetime.datetime.combine(
            after_local.date() + datetime.timedelta(days=1), local_time, tzinfo=tz
        )
    return candidate


def _require(raw: dict[str, object], key: str) -> object:
    if key not in raw:
        raise InvalidCallConfigError(f"call_config missing required key {key!r}")
    return raw[key]


def _require_list(raw: dict[str, object], key: str) -> list[object]:
    value = _require(raw, key)
    if not isinstance(value, list):
        raise InvalidCallConfigError(f"call_config.{key} must be a list")
    return value


def _parse_time(value: object) -> datetime.time:
    if not isinstance(value, str):
        raise InvalidCallConfigError(f"expected a HH:MM time string, got {value!r}")
    return datetime.time.fromisoformat(value)


def _parse_range(value: object) -> TimeRange:
    if not isinstance(value, dict) or "start" not in value or "end" not in value:
        raise InvalidCallConfigError(f"expected {{'start': .., 'end': ..}}, got {value!r}")
    return TimeRange(start=_parse_time(value["start"]), end=_parse_time(value["end"]))
