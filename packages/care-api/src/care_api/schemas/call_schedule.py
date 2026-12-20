"""Scheduling a patient's check-in call (dev-only, ``scheduler.dev_caller``)."""

from __future__ import annotations

import datetime
import uuid

from pydantic import field_validator, model_validator

from care_api.schemas.common import InputModel, ORMModel


class CallScheduleUpdate(InputModel):
    """Turn the daily call on or off, and set its time (India local time)."""

    enabled: bool
    daily_time: datetime.time | None = None

    @field_validator("daily_time")
    @classmethod
    def _whole_minutes_no_zone(cls, value: datetime.time | None) -> datetime.time | None:
        if value is None:
            return None
        if value.tzinfo is not None:
            raise ValueError("daily_time is India local time; do not send a time zone")
        return value.replace(second=0, microsecond=0)

    @model_validator(mode="after")
    def _a_schedule_that_is_on_needs_a_time(self) -> CallScheduleUpdate:
        if self.enabled and self.daily_time is None:
            raise ValueError("pick a time before turning the daily call on")
        return self


class CallScheduleRead(ORMModel):
    patient_id: uuid.UUID
    enabled: bool
    daily_time: datetime.time | None
    #: A pending one-shot "call in 1 minute", if any.
    once_at: datetime.datetime | None
    #: When the next call is due, or ``None`` if nothing is scheduled.
    next_call_at: datetime.datetime | None
    #: Calls the scheduler has tried to start today (India date), toward the daily cap.
    attempts_today: int
    max_attempts_per_day: int
    last_attempt_at: datetime.datetime | None
    #: Why the last attempt did or did not go (never contains a phone number).
    last_message: str | None
