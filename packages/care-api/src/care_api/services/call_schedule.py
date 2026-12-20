"""When to ring a patient (dev-only; ``scheduler.dev_caller`` acts on this).

Two halves. The **rules** (``decide``, ``next_call_at``) are pure: a schedule row
and a clock passed in, no I/O. The **records** (``get_call_schedule`` and friends)
read and write ``call_schedules`` and audit every change.

Safety rules the scheduler cannot get around, because they live here:

* off by default: no row, or ``enabled`` false and no one-shot, means no call;
* never outside the schedule: a call may only *start* within ``CALL_WINDOW`` after
  the scheduled time, so a scheduler that was down at 09:00 does not ring at noon;
* at most ``MAX_ATTEMPTS_PER_DAY`` start-call requests per patient per India day,
  counted before the request is made;
* a second attempt only inside the same window, ``RETRY_GAP`` after the first, and
  only if the first call did not reach the patient.

Nothing here makes a clinical decision: it is only about *when* to place a call.
"""

from __future__ import annotations

import datetime
import enum
import uuid
import zoneinfo
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.models import CallSchedule, Patient
from care_api.schemas.call_schedule import CallScheduleRead, CallScheduleUpdate
from care_api.services.audit import record_audit_event
from care_api.services.errors import NotFoundError

#: CLAUDE.md: store UTC, render in Asia/Kolkata. A schedule's daily time is India local.
SCHEDULE_TZ = zoneinfo.ZoneInfo("Asia/Kolkata")
MAX_ATTEMPTS_PER_DAY = 2
CALL_WINDOW = datetime.timedelta(minutes=15)
RETRY_GAP = datetime.timedelta(minutes=5)
CALL_SOON_DELAY = datetime.timedelta(seconds=60)
_MESSAGE_LIMIT = 200


class Action(enum.StrEnum):
    CALL = "call"  # start the call now
    WAIT = "wait"  # due, but not yet (another call is open, or the retry gap)
    SKIP = "skip"  # nothing to do


@dataclass(frozen=True)
class Decision:
    action: Action
    reason: str


def india_date(now: datetime.datetime) -> datetime.date:
    return now.astimezone(SCHEDULE_TZ).date()


def attempts_today(schedule: CallSchedule, now: datetime.datetime) -> int:
    """Attempts counted for today's India date (the count resets on a new day)."""
    return schedule.attempts_today if schedule.attempts_date == india_date(now) else 0


def _daily_slot(schedule: CallSchedule, day: datetime.date) -> datetime.datetime | None:
    if not schedule.enabled or schedule.daily_time is None:
        return None
    return datetime.datetime.combine(day, schedule.daily_time, tzinfo=SCHEDULE_TZ).astimezone(
        datetime.UTC
    )


def active_slot(schedule: CallSchedule, now: datetime.datetime) -> datetime.datetime | None:
    """The scheduled time whose call window contains ``now``, else ``None``."""
    once = schedule.once_at
    if once is not None and once <= now < once + CALL_WINDOW:
        return once
    daily = _daily_slot(schedule, india_date(now))
    if daily is not None and daily <= now < daily + CALL_WINDOW:
        return daily
    return None


def decide(
    schedule: CallSchedule,
    *,
    now: datetime.datetime,
    call_in_progress: bool,
    previous_call_reached_patient: bool,
) -> Decision:
    """Should the scheduler start a call for this patient right now?"""
    if attempts_today(schedule, now) >= MAX_ATTEMPTS_PER_DAY:
        return Decision(Action.SKIP, f"already tried {MAX_ATTEMPTS_PER_DAY} times today")
    slot = active_slot(schedule, now)
    if slot is None:
        return Decision(Action.SKIP, "not due")
    already_tried = schedule.last_attempt_at is not None and schedule.last_attempt_at >= slot
    if already_tried and previous_call_reached_patient:
        return Decision(Action.SKIP, "the patient was already reached")
    if call_in_progress:
        return Decision(Action.WAIT, "another call is in progress")
    if (
        already_tried
        and schedule.last_attempt_at is not None
        and now - schedule.last_attempt_at < RETRY_GAP
    ):
        return Decision(Action.WAIT, "waiting before the second attempt")
    return Decision(Action.CALL, "second attempt" if already_tried else "due now")


def next_call_at(schedule: CallSchedule | None, now: datetime.datetime) -> datetime.datetime | None:
    """The next time a call is due, for display; ``None`` when nothing is scheduled."""
    if schedule is None:
        return None
    candidates: list[datetime.datetime] = []
    if schedule.once_at is not None and schedule.once_at + CALL_WINDOW > now:
        candidates.append(schedule.once_at)
    today = india_date(now)
    today_slot = _daily_slot(schedule, today)
    if today_slot is not None:
        tried_this_slot = (
            schedule.last_attempt_at is not None and schedule.last_attempt_at >= today_slot
        )
        if today_slot + CALL_WINDOW > now and not tried_this_slot:
            candidates.append(today_slot)
        else:
            tomorrow = _daily_slot(schedule, today + datetime.timedelta(days=1))
            assert tomorrow is not None  # enabled with a time, as for today
            candidates.append(tomorrow)
    return min(candidates) if candidates else None


# --------------------------------------------------------------------------- #
# Records
# --------------------------------------------------------------------------- #


def _require_patient(session: Session, patient_id: uuid.UUID) -> Patient:
    patient = session.get(Patient, patient_id)
    if patient is None:
        raise NotFoundError(f"patient {patient_id} not found")
    return patient


def _find(session: Session, patient_id: uuid.UUID) -> CallSchedule | None:
    return session.scalars(
        select(CallSchedule).where(CallSchedule.patient_id == patient_id)
    ).first()


def _get_or_create(session: Session, patient_id: uuid.UUID) -> CallSchedule:
    schedule = _find(session, patient_id)
    if schedule is None:
        schedule = CallSchedule(patient_id=patient_id, enabled=False, attempts_today=0)
        session.add(schedule)
        session.flush()
    return schedule


def _read(
    schedule: CallSchedule | None, patient_id: uuid.UUID, now: datetime.datetime
) -> CallScheduleRead:
    return CallScheduleRead(
        patient_id=patient_id,
        enabled=schedule.enabled if schedule else False,
        daily_time=schedule.daily_time if schedule else None,
        once_at=schedule.once_at if schedule else None,
        next_call_at=next_call_at(schedule, now),
        attempts_today=attempts_today(schedule, now) if schedule else 0,
        max_attempts_per_day=MAX_ATTEMPTS_PER_DAY,
        last_attempt_at=schedule.last_attempt_at if schedule else None,
        last_message=schedule.last_message if schedule else None,
    )


def _snapshot(schedule: CallSchedule) -> dict[str, object]:
    return {
        "enabled": schedule.enabled,
        "daily_time": schedule.daily_time.isoformat() if schedule.daily_time else None,
        "once_at": schedule.once_at.isoformat() if schedule.once_at else None,
        "attempts_today": schedule.attempts_today,
    }


def get_call_schedule(
    session: Session, patient_id: uuid.UUID, *, now: datetime.datetime
) -> CallScheduleRead:
    _require_patient(session, patient_id)
    return _read(_find(session, patient_id), patient_id, now)


def set_call_schedule(
    session: Session,
    patient_id: uuid.UUID,
    payload: CallScheduleUpdate,
    *,
    actor_user_id: uuid.UUID,
    now: datetime.datetime,
) -> CallScheduleRead:
    _require_patient(session, patient_id)
    schedule = _get_or_create(session, patient_id)
    before = _snapshot(schedule)
    schedule.enabled = payload.enabled
    schedule.daily_time = payload.daily_time
    schedule.updated_at = now
    session.flush()
    _audit(session, schedule, "call_schedule.updated", actor_user_id, before)
    return _read(schedule, patient_id, now)


def request_call_soon(
    session: Session, patient_id: uuid.UUID, *, actor_user_id: uuid.UUID, now: datetime.datetime
) -> CallScheduleRead:
    """The demo's "call in 1 minute": a one-shot, independent of the daily schedule."""
    _require_patient(session, patient_id)
    schedule = _get_or_create(session, patient_id)
    before = _snapshot(schedule)
    schedule.once_at = now + CALL_SOON_DELAY
    schedule.updated_at = now
    session.flush()
    _audit(session, schedule, "call_schedule.call_soon_requested", actor_user_id, before)
    return _read(schedule, patient_id, now)


def begin_attempt(session: Session, schedule: CallSchedule, *, now: datetime.datetime) -> None:
    """Count an attempt *before* the start-call request is made, so the daily cap
    holds even if the scheduler dies mid-request. Uses up a one-shot. Flushes."""
    before = _snapshot(schedule)
    slot = active_slot(schedule, now)
    today = india_date(now)
    if schedule.attempts_date != today:
        schedule.attempts_date = today
        schedule.attempts_today = 0
    schedule.attempts_today += 1
    schedule.last_attempt_at = now
    schedule.last_message = None
    if slot is not None and slot == schedule.once_at:
        schedule.once_at = None
    schedule.updated_at = now
    session.flush()
    _audit(session, schedule, "call_schedule.attempt_started", None, before)


def note_attempt_result(
    session: Session, schedule: CallSchedule, message: str, *, now: datetime.datetime
) -> None:
    """Record why the last attempt did or did not go. Flushes."""
    before = _snapshot(schedule)
    schedule.last_message = message[:_MESSAGE_LIMIT]
    schedule.updated_at = now
    session.flush()
    _audit(session, schedule, "call_schedule.attempt_result", None, before)


def _audit(
    session: Session,
    schedule: CallSchedule,
    event_type: str,
    actor_user_id: uuid.UUID | None,
    before: dict[str, object],
) -> None:
    record_audit_event(
        session,
        actor_kind="user" if actor_user_id else "system",
        actor_id=actor_user_id,
        patient_id=schedule.patient_id,
        event_type=event_type,
        subject_table="call_schedules",
        subject_id=schedule.id,
        before=before,
        after={**_snapshot(schedule), "last_message": schedule.last_message},
    )
