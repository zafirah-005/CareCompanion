"""A lightweight, **dev-only** caller: rings a patient at a set time.

    uv run python -m scheduler.dev_caller            # runs until you stop it
    uv run python -m scheduler.dev_caller --once     # one pass, then exit

Not Temporal. Every few seconds it looks at the ``call_schedules`` rows and, when
one is due, starts the call through the **same care-api endpoint as the dashboard's
"Generate call" button** (``POST /patients/{id}/calls``), so every check that
endpoint makes (active programme, voice-contact consent, voice-runner's own
allowlist and development-only guards) applies unchanged.

Dev-safe by construction:

* **off by default**: it does nothing for a patient with no schedule, a schedule
  that is off, or no one-shot "call in 1 minute" pending;
* **development only**: refuses to start in any other environment;
* **allowlisted numbers only**: a patient whose number is not in
  ``TWILIO_ALLOWED_TO_NUMBERS`` is never called (voice-runner checks again);
* **one call at a time**: at most one start-call request per pass, and none while
  any call is still open;
* **max 2 attempts per day per patient** and **never outside the schedule**: the
  rules are in ``care_api.services.call_schedule`` (``decide``), a pure function
  of the schedule row and the clock. An attempt is counted before the request is
  made, so the cap holds even if this process dies mid-request.

Nothing here makes a clinical decision; it only decides *when* to place a call.
"""

from __future__ import annotations

import argparse
import datetime
import os
import sys
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from care_api.config import get_settings
from care_api.db import make_engine, make_session_factory
from care_api.db.enums import CallDisposition
from care_api.db.models import CallAttempt, CallSchedule, Patient
from care_api.dev_seed import DEMO_CLINICIAN_ID
from care_api.services import call_schedule as schedule_service
from care_api.services.call_schedule import Action

DEV_ENVIRONMENT = "development"
DEFAULT_CARE_API_URL = "http://127.0.0.1:8000"
DEFAULT_POLL_SECONDS = 10.0
_REQUEST_TIMEOUT_S = 40.0
#: A call row with no end time is "open" for this long; the voice-runner sweep ends
#: anything older, so a stuck row never blocks the scheduler for good.
_OPEN_CALL_MAX_AGE = datetime.timedelta(minutes=15)
_REACHED = frozenset({CallDisposition.COMPLETED, CallDisposition.PARTIAL})


class NotDevelopmentError(RuntimeError):
    """The dev-only scheduler was started outside the development environment."""


@dataclass(frozen=True)
class Outcome:
    patient_id: uuid.UUID
    message: str


def parse_allowlist(raw: str) -> frozenset[str]:
    return frozenset(part.strip() for part in raw.split(",") if part.strip())


class DevCaller:
    def __init__(
        self,
        *,
        session_factory: Callable[[], Session],
        http: httpx.Client,
        allowed_numbers: frozenset[str],
        acting_user_id: uuid.UUID,
        environment: str,
    ) -> None:
        if environment != DEV_ENVIRONMENT:
            raise NotDevelopmentError(
                f"the dev scheduler only runs in development, not {environment!r}"
            )
        self._session_factory = session_factory
        self._http = http
        self._allowed = allowed_numbers
        self._acting_user_id = acting_user_id

    def tick(self, now: datetime.datetime) -> Outcome | None:
        """One pass. Starts at most one call; returns what it did, or ``None``."""
        with self._session_factory() as session:
            schedules = session.scalars(
                select(CallSchedule).where(
                    or_(CallSchedule.enabled.is_(True), CallSchedule.once_at.is_not(None))
                )
            ).all()
            if not schedules:
                return None
            in_progress = _a_call_is_open(session, now)
            for schedule in schedules:
                decision = schedule_service.decide(
                    schedule,
                    now=now,
                    call_in_progress=in_progress,
                    previous_call_reached_patient=_previous_call_reached(session, schedule),
                )
                if decision.action is not Action.CALL:
                    continue
                return self._start_call(session, schedule, now, decision.reason)
        return None

    def _start_call(
        self, session: Session, schedule: CallSchedule, now: datetime.datetime, reason: str
    ) -> Outcome:
        patient = session.get(Patient, schedule.patient_id)
        if patient is None or patient.phone_e164 not in self._allowed:
            # Not counted as an attempt: nothing was requested.
            schedule_service.note_attempt_result(
                session, schedule, "not called: this number is not on the allowlist", now=now
            )
            session.commit()
            return Outcome(schedule.patient_id, "not called: number not on the allowlist")

        schedule_service.begin_attempt(session, schedule, now=now)
        session.commit()  # the attempt is on record before the request goes out

        message = self._request_call(schedule.patient_id)
        schedule_service.note_attempt_result(session, schedule, message, now=now)
        session.commit()
        return Outcome(schedule.patient_id, f"{reason}: {message}")

    def _request_call(self, patient_id: uuid.UUID) -> str:
        try:
            response = self._http.post(
                f"/patients/{patient_id}/calls",
                json={},
                headers={"X-Acting-User-Id": str(self._acting_user_id)},
            )
        except httpx.HTTPError:
            return "care-api could not be reached; no call was started"
        if response.status_code == httpx.codes.CREATED:
            return "call started"
        return f"the call was refused ({response.status_code}): {_refusal_detail(response)}"


def _refusal_detail(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        return "no reason given"
    if isinstance(detail, dict):
        detail = detail.get("message")
    return detail if isinstance(detail, str) and detail else "no reason given"


def _a_call_is_open(session: Session, now: datetime.datetime) -> bool:
    return (
        session.scalars(
            select(CallAttempt.id)
            .where(
                CallAttempt.ended_at.is_(None), CallAttempt.created_at > now - _OPEN_CALL_MAX_AGE
            )
            .limit(1)
        ).first()
        is not None
    )


def _previous_call_reached(session: Session, schedule: CallSchedule) -> bool:
    """Did the call the scheduler last started reach the patient (finished or part-way)?"""
    if schedule.last_attempt_at is None:
        return False
    disposition = session.scalars(
        select(CallAttempt.disposition)
        .where(
            CallAttempt.patient_id == schedule.patient_id,
            CallAttempt.created_at >= schedule.last_attempt_at,
        )
        .order_by(CallAttempt.created_at.desc())
        .limit(1)
    ).first()
    return disposition in _REACHED


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="scheduler.dev_caller", description=__doc__)
    parser.add_argument(
        "--care-api-url", default=os.environ.get("CARE_API_URL", DEFAULT_CARE_API_URL)
    )
    parser.add_argument("--poll-seconds", type=float, default=DEFAULT_POLL_SECONDS)
    parser.add_argument("--once", action="store_true", help="run one pass and exit")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    settings = get_settings()
    engine = make_engine(settings.database_url_system)
    try:
        with httpx.Client(base_url=args.care_api_url, timeout=_REQUEST_TIMEOUT_S) as http:
            try:
                caller = DevCaller(
                    session_factory=make_session_factory(engine),
                    http=http,
                    allowed_numbers=parse_allowlist(settings.twilio_allowed_to_numbers),
                    acting_user_id=DEMO_CLINICIAN_ID,
                    environment=settings.environment,
                )
            except NotDevelopmentError as exc:
                print(f"refusing to start: {exc}", file=sys.stderr)
                return 1
            print(f"dev scheduler running against {args.care_api_url} (Ctrl+C to stop)", flush=True)
            while True:
                outcome = caller.tick(datetime.datetime.now(datetime.UTC))
                if outcome is not None:
                    print(f"patient {outcome.patient_id}: {outcome.message}", flush=True)
                if args.once:
                    return 0
                time.sleep(args.poll_seconds)
    except KeyboardInterrupt:
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":  # pragma: no cover - exercised via `python -m`
    raise SystemExit(main())
