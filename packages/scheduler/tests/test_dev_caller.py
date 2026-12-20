"""The dev-only caller: it rings only when a schedule says so, one call at a time,
at most twice a day, only allowlisted numbers, never outside the window. The
care-api endpoint is a fake (httpx.MockTransport); the database is real."""

from __future__ import annotations

import datetime
import json
import uuid
from collections.abc import Callable
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from care_api.db.enums import CallDirection, CallDisposition, LanguageCode
from care_api.db.models import CallAttempt, CallSchedule, Patient
from care_api.schemas.onboarding import PatientOnboardingResult
from scheduler import dev_caller
from scheduler.dev_caller import DevCaller, NotDevelopmentError, parse_allowlist

UTC = datetime.UTC
#: 09:30 India time on 2026-10-15.
NOW = datetime.datetime(2026, 10, 15, 4, 0, tzinfo=UTC)
#: The schedule is for 09:25 India time, so NOW is five minutes into its window.
NINE_TWENTY_FIVE = datetime.time(9, 25)
PHONE = "+919812345678"
ACTOR = uuid.UUID("00000000-0000-0000-0000-000000000001")

Handler = Callable[[httpx.Request], httpx.Response]


class _Requests:
    def __init__(self, handler: Handler | None = None) -> None:
        self.seen: list[httpx.Request] = []
        self._handler = handler or (lambda request: httpx.Response(201, json={"status": "calling"}))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        return self._handler(request)


def _caller(
    session_factory: sessionmaker[Session],
    requests: _Requests,
    *,
    allowed: frozenset[str] = frozenset({PHONE}),
    environment: str = "development",
) -> DevCaller:
    http = httpx.Client(transport=httpx.MockTransport(requests), base_url="http://care-api.test")
    return DevCaller(
        session_factory=session_factory,
        http=http,
        allowed_numbers=allowed,
        acting_user_id=ACTOR,
        environment=environment,
    )


def _schedule(db_session: Session, patient_id: uuid.UUID, **fields: object) -> CallSchedule:
    base: dict[str, object] = {
        "patient_id": patient_id,
        "enabled": True,
        "daily_time": NINE_TWENTY_FIVE,
        "attempts_today": 0,
    }
    row = CallSchedule(**{**base, **fields})
    db_session.add(row)
    db_session.commit()
    return row


def _reload(db_session: Session, row: CallSchedule) -> CallSchedule:
    db_session.expire_all()
    fresh = db_session.get(CallSchedule, row.id)
    assert fresh is not None
    return fresh


def _call_row(
    db_session: Session,
    registered: PatientOnboardingResult,
    *,
    created_at: datetime.datetime,
    ended: bool,
    disposition: CallDisposition | None = None,
) -> None:
    db_session.add(
        CallAttempt(
            patient_id=registered.patient.id,
            programme_id=registered.programme.id,
            direction=CallDirection.OUTBOUND,
            purpose="morning_checkin",
            language_used=LanguageCode.ENGLISH,
            created_at=created_at,
            ended_at=created_at + datetime.timedelta(minutes=2) if ended else None,
            disposition=disposition,
        )
    )
    db_session.commit()


# --------------------------------------------------------------------------- #
# Dev-only, and off by default
# --------------------------------------------------------------------------- #


def test_it_refuses_to_run_outside_development(session_factory: sessionmaker[Session]) -> None:
    with pytest.raises(NotDevelopmentError, match="development"):
        _caller(session_factory, _Requests(), environment="production")


def test_with_no_schedule_nothing_is_ever_called(
    session_factory: sessionmaker[Session], registered_patient: PatientOnboardingResult
) -> None:
    requests = _Requests()

    assert _caller(session_factory, requests).tick(NOW) is None
    assert requests.seen == []


def test_a_schedule_that_is_off_is_never_called(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
) -> None:
    _schedule(db_session, registered_patient.patient.id, enabled=False)
    requests = _Requests()

    assert _caller(session_factory, requests).tick(NOW) is None
    assert requests.seen == []


# --------------------------------------------------------------------------- #
# A call goes through the same endpoint as the Generate call button
# --------------------------------------------------------------------------- #


def test_a_due_call_is_started_through_the_generate_call_endpoint(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
) -> None:
    row = _schedule(db_session, registered_patient.patient.id)
    requests = _Requests()

    outcome = _caller(session_factory, requests).tick(NOW)

    [request] = requests.seen
    assert request.method == "POST"
    assert request.url.path == f"/patients/{registered_patient.patient.id}/calls"
    assert request.headers["X-Acting-User-Id"] == str(ACTOR)
    assert json.loads(request.content) == {}
    assert outcome is not None and "call started" in outcome.message
    row = _reload(db_session, row)
    assert (row.attempts_today, row.last_attempt_at, row.last_message) == (1, NOW, "call started")


def test_a_one_shot_call_in_a_minute_works_with_the_daily_schedule_off_and_is_used_up(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
) -> None:
    row = _schedule(
        db_session,
        registered_patient.patient.id,
        enabled=False,
        daily_time=None,
        once_at=NOW - datetime.timedelta(seconds=10),
    )
    requests = _Requests()
    caller = _caller(session_factory, requests)

    assert caller.tick(NOW) is not None
    assert len(requests.seen) == 1
    assert _reload(db_session, row).once_at is None
    assert caller.tick(NOW + datetime.timedelta(seconds=30)) is None  # no repeat
    assert len(requests.seen) == 1


# --------------------------------------------------------------------------- #
# Dev-safety rules
# --------------------------------------------------------------------------- #


def test_a_number_that_is_not_on_the_allowlist_is_never_called_or_counted(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
) -> None:
    row = _schedule(db_session, registered_patient.patient.id)
    requests = _Requests()

    outcome = _caller(session_factory, requests, allowed=frozenset({"+919800000000"})).tick(NOW)

    assert requests.seen == []
    assert outcome is not None and "not on the allowlist" in outcome.message
    row = _reload(db_session, row)
    assert row.attempts_today == 0
    assert row.last_message == "not called: this number is not on the allowlist"
    assert PHONE not in (row.last_message or "")


def test_it_never_calls_outside_the_time_the_schedule_says(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
) -> None:
    _schedule(db_session, registered_patient.patient.id)
    requests = _Requests()
    caller = _caller(session_factory, requests)

    assert caller.tick(NOW - datetime.timedelta(minutes=10)) is None  # before 09:25
    assert caller.tick(NOW + datetime.timedelta(hours=3)) is None  # scheduler was down
    assert requests.seen == []


def test_no_call_starts_while_another_call_is_open_but_a_stuck_old_one_does_not_block(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
) -> None:
    _schedule(db_session, registered_patient.patient.id)
    requests = _Requests()
    caller = _caller(session_factory, requests)

    _call_row(
        db_session, registered_patient, created_at=NOW - datetime.timedelta(minutes=1), ended=False
    )
    assert caller.tick(NOW) is None  # a call is open: wait
    assert requests.seen == []

    stuck = db_session.scalars(select(CallAttempt)).one()
    stuck.created_at = NOW - datetime.timedelta(minutes=40)
    db_session.commit()
    assert caller.tick(NOW) is not None  # too old to still be a live call
    assert len(requests.seen) == 1


def test_only_one_call_is_started_per_pass_even_when_two_patients_are_due(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
) -> None:
    second = Patient(
        facility_id=registered_patient.patient.facility_id,
        full_name="Second Patient",
        phone_e164="+919800000088",
        preferred_language=LanguageCode.ENGLISH,
    )
    db_session.add(second)
    db_session.commit()
    _schedule(db_session, registered_patient.patient.id)
    _schedule(db_session, second.id)
    requests = _Requests()
    caller = _caller(session_factory, requests, allowed=frozenset({PHONE, "+919800000088"}))

    caller.tick(NOW)
    assert len(requests.seen) == 1
    caller.tick(NOW + datetime.timedelta(seconds=10))
    assert len(requests.seen) == 2
    assert requests.seen[0].url.path != requests.seen[1].url.path


def test_at_most_two_attempts_a_day_with_a_gap_and_none_after_a_third(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
) -> None:
    row = _schedule(db_session, registered_patient.patient.id)
    requests = _Requests(lambda request: httpx.Response(409, json={"detail": "busy"}))
    caller = _caller(session_factory, requests)

    assert caller.tick(NOW) is not None  # first attempt
    assert caller.tick(NOW + datetime.timedelta(minutes=2)) is None  # too soon to retry
    second = caller.tick(NOW + datetime.timedelta(minutes=6))
    assert second is not None and second.message.startswith("second attempt")
    assert caller.tick(NOW + datetime.timedelta(minutes=8)) is None  # a third is never made

    assert len(requests.seen) == 2
    assert _reload(db_session, row).attempts_today == 2


def test_a_patient_who_was_reached_is_not_called_again_that_day(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
) -> None:
    _schedule(db_session, registered_patient.patient.id)
    requests = _Requests()
    caller = _caller(session_factory, requests)
    assert caller.tick(NOW) is not None
    _call_row(
        db_session,
        registered_patient,
        created_at=NOW + datetime.timedelta(seconds=5),
        ended=True,
        disposition=CallDisposition.COMPLETED,
    )

    assert caller.tick(NOW + datetime.timedelta(minutes=6)) is None
    assert len(requests.seen) == 1


# --------------------------------------------------------------------------- #
# What went wrong is recorded, not hidden
# --------------------------------------------------------------------------- #


def test_a_refusal_is_recorded_with_its_reason(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
) -> None:
    row = _schedule(db_session, registered_patient.patient.id)
    requests = _Requests(
        lambda request: httpx.Response(
            403, json={"detail": {"message": "this patient has not granted voice-contact consent"}}
        )
    )

    _caller(session_factory, requests).tick(NOW)

    message = _reload(db_session, row).last_message
    assert message == (
        "the call was refused (403): this patient has not granted voice-contact consent"
    )


def test_care_api_being_down_is_recorded_and_still_counts_as_an_attempt(
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    row = _schedule(db_session, registered_patient.patient.id)

    _caller(session_factory, _Requests(down)).tick(NOW)

    row = _reload(db_session, row)
    assert row.attempts_today == 1
    assert row.last_message == "care-api could not be reached; no call was started"


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(409, json={"detail": "already calling"}), "already calling"),
        (httpx.Response(502, content=b"<html>bad gateway</html>"), "no reason given"),
        (httpx.Response(500, json={"detail": {"other": 1}}), "no reason given"),
        (httpx.Response(500, json=["not", "a", "dict"]), "no reason given"),
    ],
)
def test_refusal_detail_reads_the_reason_or_says_none_was_given(
    response: httpx.Response, expected: str
) -> None:
    assert dev_caller._refusal_detail(response) == expected


def test_the_allowlist_is_a_comma_separated_list() -> None:
    assert parse_allowlist(" +911 , +912,, ") == frozenset({"+911", "+912"})
    assert parse_allowlist("") == frozenset()


# --------------------------------------------------------------------------- #
# The command
# --------------------------------------------------------------------------- #


def _settings(system_url: str, *, environment: str = "development") -> SimpleNamespace:
    return SimpleNamespace(
        database_url_system=system_url, twilio_allowed_to_numbers=PHONE, environment=environment
    )


def test_main_refuses_to_start_outside_development(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    migrated_db: str,
    system_url: str,
) -> None:
    monkeypatch.setattr(
        dev_caller, "get_settings", lambda: _settings(system_url, environment="staging")
    )

    assert dev_caller.main(["--once"]) == 1
    assert "only runs in development" in capsys.readouterr().err


def test_main_runs_one_pass_and_says_what_it_did(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    session_factory: sessionmaker[Session],
    db_session: Session,
    registered_patient: PatientOnboardingResult,
    system_url: str,
) -> None:
    requests = _Requests()
    real_client = httpx.Client
    monkeypatch.setattr(dev_caller, "get_settings", lambda: _settings(system_url))
    monkeypatch.setattr(
        dev_caller.httpx,
        "Client",
        lambda **kw: real_client(transport=httpx.MockTransport(requests), **kw),
    )
    # A one-shot that is due right now, whatever the real clock says.
    _schedule(
        db_session,
        registered_patient.patient.id,
        enabled=False,
        daily_time=None,
        once_at=datetime.datetime.now(UTC) - datetime.timedelta(seconds=5),
    )

    assert dev_caller.main(["--once", "--care-api-url", "http://care-api.test"]) == 0

    assert len(requests.seen) == 1
    out = capsys.readouterr().out
    assert "dev scheduler running against http://care-api.test" in out
    assert f"patient {registered_patient.patient.id}: due now: call started" in out


def test_main_keeps_polling_until_it_is_stopped(
    monkeypatch: pytest.MonkeyPatch, migrated_db: str, system_url: str
) -> None:
    sleeps: list[float] = []

    def stop(seconds: float) -> None:
        sleeps.append(seconds)
        raise KeyboardInterrupt

    monkeypatch.setattr(dev_caller, "get_settings", lambda: _settings(system_url))
    monkeypatch.setattr(dev_caller, "time", SimpleNamespace(sleep=stop))

    assert dev_caller.main(["--poll-seconds", "3"]) == 0
    assert sleeps == [3.0]
