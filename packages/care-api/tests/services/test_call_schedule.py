"""When to ring a patient: the pure rules first (no database), then the records."""

from __future__ import annotations

import datetime
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.models import AuditLog, CallSchedule
from care_api.schemas.call_schedule import CallScheduleUpdate
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.services import call_schedule as svc
from care_api.services.call_schedule import Action
from care_api.services.errors import NotFoundError

UTC = datetime.UTC
#: 09:00 India time on 2026-10-15 is 03:30 UTC.
SLOT = datetime.datetime(2026, 10, 15, 3, 30, tzinfo=UTC)
NINE = datetime.time(9, 0)


def at(minutes_after_slot: float) -> datetime.datetime:
    return SLOT + datetime.timedelta(minutes=minutes_after_slot)


def schedule(**fields: object) -> CallSchedule:
    base: dict[str, object] = {
        "patient_id": uuid.uuid4(),
        "enabled": True,
        "daily_time": NINE,
        "attempts_today": 0,
    }
    return CallSchedule(**{**base, **fields})


def decide(s: CallSchedule, now: datetime.datetime, *, busy: bool = False, reached: bool = False):  # type: ignore[no-untyped-def]
    return svc.decide(s, now=now, call_in_progress=busy, previous_call_reached_patient=reached)


# --------------------------------------------------------------------------- #
# Off by default, and never outside the schedule
# --------------------------------------------------------------------------- #


def test_a_schedule_that_is_off_never_calls() -> None:
    off = schedule(enabled=False)

    assert decide(off, at(1)).action is Action.SKIP
    assert svc.next_call_at(off, at(-60)) is None
    assert svc.next_call_at(None, at(0)) is None


def test_it_calls_only_inside_the_window_after_the_scheduled_time() -> None:
    s = schedule()

    assert decide(s, at(-1)).action is Action.SKIP  # a minute early
    assert decide(s, at(0)).action is Action.CALL  # on time
    assert decide(s, at(14)).action is Action.CALL  # still inside the window
    assert decide(s, at(15)).action is Action.SKIP  # window over: never a late call
    assert decide(s, at(180)).action is Action.SKIP  # scheduler was down until noon


def test_the_daily_time_is_india_time_not_utc() -> None:
    s = schedule()

    assert decide(s, datetime.datetime(2026, 10, 15, 9, 0, tzinfo=UTC)).action is Action.SKIP
    assert decide(s, datetime.datetime(2026, 10, 15, 3, 31, tzinfo=UTC)).action is Action.CALL


# --------------------------------------------------------------------------- #
# Two attempts a day at most; one call at a time
# --------------------------------------------------------------------------- #


def test_at_most_two_attempts_per_india_day() -> None:
    today = datetime.date(2026, 10, 15)

    two_done = schedule(attempts_today=2, attempts_date=today)
    assert decide(two_done, at(1)).action is Action.SKIP
    assert "2 times" in decide(two_done, at(1)).reason

    # Yesterday's count does not carry over.
    yesterday = schedule(attempts_today=2, attempts_date=today - datetime.timedelta(days=1))
    assert decide(yesterday, at(1)).action is Action.CALL
    assert svc.attempts_today(yesterday, at(1)) == 0


def test_a_second_attempt_waits_then_goes_only_if_the_first_did_not_reach_the_patient() -> None:
    first = at(1)
    s = schedule(attempts_today=1, attempts_date=datetime.date(2026, 10, 15), last_attempt_at=first)

    assert decide(s, at(3)).action is Action.WAIT  # too soon after the first
    assert decide(s, at(7)).action is Action.CALL  # gap passed, not reached
    assert decide(s, at(7)).reason == "second attempt"
    assert decide(s, at(7), reached=True).action is Action.SKIP  # already reached
    assert decide(s, at(16)).action is Action.SKIP  # window over


def test_it_waits_while_another_call_is_in_progress() -> None:
    assert decide(schedule(), at(1), busy=True).action is Action.WAIT


# --------------------------------------------------------------------------- #
# "Call in 1 minute" is a one-shot, independent of the daily schedule
# --------------------------------------------------------------------------- #


def test_a_one_shot_calls_even_when_the_daily_schedule_is_off_and_only_in_its_window() -> None:
    once = datetime.datetime(2026, 10, 15, 12, 0, tzinfo=UTC)
    s = schedule(enabled=False, daily_time=None, once_at=once)

    assert decide(s, once - datetime.timedelta(seconds=30)).action is Action.SKIP
    assert decide(s, once + datetime.timedelta(seconds=5)).action is Action.CALL
    assert decide(s, once + datetime.timedelta(minutes=16)).action is Action.SKIP


# --------------------------------------------------------------------------- #
# "Next call at ..."
# --------------------------------------------------------------------------- #


def test_next_call_is_today_before_the_time_and_tomorrow_after_it() -> None:
    s = schedule()
    tomorrow = SLOT + datetime.timedelta(days=1)

    assert svc.next_call_at(s, at(-120)) == SLOT
    assert svc.next_call_at(s, at(5)) == SLOT  # inside the window, not yet tried
    assert svc.next_call_at(s, at(20)) == tomorrow
    done = schedule(last_attempt_at=at(1))
    assert svc.next_call_at(done, at(5)) == tomorrow  # today's call already went


def test_next_call_prefers_a_pending_one_shot_when_it_is_sooner() -> None:
    soon = at(-119)
    s = schedule(once_at=soon)

    assert svc.next_call_at(s, at(-120)) == soon
    assert (
        svc.next_call_at(schedule(enabled=False, daily_time=None, once_at=soon), at(-120)) == soon
    )


# --------------------------------------------------------------------------- #
# Input rules
# --------------------------------------------------------------------------- #


def test_turning_the_schedule_on_needs_a_time_and_a_time_has_no_zone_or_seconds() -> None:
    with pytest.raises(ValueError, match="pick a time"):
        CallScheduleUpdate(enabled=True)
    with pytest.raises(ValueError, match="time zone"):
        CallScheduleUpdate(enabled=True, daily_time=datetime.time(9, 0, tzinfo=UTC))

    assert CallScheduleUpdate(enabled=False).daily_time is None
    assert CallScheduleUpdate(enabled=False, daily_time=None).daily_time is None
    assert CallScheduleUpdate(enabled=True, daily_time=datetime.time(9, 0, 42)).daily_time == NINE


# --------------------------------------------------------------------------- #
# Records (database)
# --------------------------------------------------------------------------- #


def test_a_patient_with_no_schedule_reads_as_off(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    read = svc.get_call_schedule(db_session, registered_patient.patient.id, now=at(0))

    assert (read.enabled, read.daily_time, read.once_at, read.next_call_at) == (
        False,
        None,
        None,
        None,
    )
    assert read.attempts_today == 0 and read.max_attempts_per_day == 2
    assert db_session.scalars(select(CallSchedule)).all() == []  # reading creates nothing


def test_setting_the_schedule_is_saved_audited_and_shows_the_next_call(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    patient_id = registered_patient.patient.id

    read = svc.set_call_schedule(
        db_session,
        patient_id,
        CallScheduleUpdate(enabled=True, daily_time=NINE),
        actor_user_id=actor_user_id,
        now=at(-120),
    )

    assert (read.enabled, read.daily_time, read.next_call_at) == (True, NINE, SLOT)
    audit = db_session.scalars(
        select(AuditLog).where(AuditLog.event_type == "call_schedule.updated")
    ).one()
    assert audit.actor_id == actor_user_id and audit.patient_id == patient_id
    assert audit.before_value["enabled"] is False  # type: ignore[index]
    assert audit.after_value["enabled"] is True  # type: ignore[index]

    off = svc.set_call_schedule(
        db_session,
        patient_id,
        CallScheduleUpdate(enabled=False, daily_time=NINE),
        actor_user_id=actor_user_id,
        now=at(-119),
    )
    assert (off.enabled, off.next_call_at) == (False, None)


def test_call_soon_sets_a_one_shot_about_a_minute_away(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    read = svc.request_call_soon(
        db_session, registered_patient.patient.id, actor_user_id=actor_user_id, now=at(0)
    )

    assert read.once_at == at(1) and read.next_call_at == at(1)
    assert read.enabled is False  # the daily schedule stays off
    event = db_session.scalars(
        select(AuditLog).where(AuditLog.event_type == "call_schedule.call_soon_requested")
    ).one()
    assert event.actor_id == actor_user_id


def test_an_attempt_is_counted_resets_on_a_new_day_and_uses_up_the_one_shot(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    patient_id = registered_patient.patient.id
    svc.request_call_soon(db_session, patient_id, actor_user_id=actor_user_id, now=at(0))
    row = db_session.scalars(select(CallSchedule)).one()

    svc.begin_attempt(db_session, row, now=at(1.5))
    assert (row.attempts_today, row.last_attempt_at, row.once_at) == (1, at(1.5), None)

    svc.begin_attempt(db_session, row, now=at(9))
    assert row.attempts_today == 2

    next_day = at(24 * 60 + 1)
    svc.begin_attempt(db_session, row, now=next_day)
    assert row.attempts_today == 1 and row.attempts_date == datetime.date(2026, 10, 16)

    svc.note_attempt_result(db_session, row, "x" * 500, now=next_day)
    assert row.last_message is not None and len(row.last_message) == 200
    kinds = {e.event_type for e in db_session.scalars(select(AuditLog))}
    assert {"call_schedule.attempt_started", "call_schedule.attempt_result"} <= kinds


def test_a_daily_attempt_leaves_a_pending_one_shot_alone(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    patient_id = registered_patient.patient.id
    svc.set_call_schedule(
        db_session,
        patient_id,
        CallScheduleUpdate(enabled=True, daily_time=NINE),
        actor_user_id=actor_user_id,
        now=at(-120),
    )
    row = db_session.scalars(select(CallSchedule)).one()
    later = at(600)
    row.once_at = later

    svc.begin_attempt(db_session, row, now=at(1))  # the daily slot, not the one-shot

    assert row.once_at == later


def test_schedule_records_for_an_unknown_patient_are_not_found(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    unknown = uuid.uuid4()

    with pytest.raises(NotFoundError):
        svc.get_call_schedule(db_session, unknown, now=at(0))
    with pytest.raises(NotFoundError):
        svc.set_call_schedule(
            db_session,
            unknown,
            CallScheduleUpdate(enabled=False),
            actor_user_id=actor_user_id,
            now=at(0),
        )
    with pytest.raises(NotFoundError):
        svc.request_call_soon(db_session, unknown, actor_user_id=actor_user_id, now=at(0))
