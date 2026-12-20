"""``voice-runner-serve``'s start-up refusals — the part that runs before any
database or port is touched. The dev-only guard itself is the carrier's
(``providers.carrier.twilio``); this proves the service honours it."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from voice_runner import service
from voice_runner.config import Settings as VoiceRunnerSettings


class _FakeCareApiSettings:
    def __init__(self, environment: str) -> None:
        self.environment = environment
        self.database_url_system = "postgresql+psycopg://unused"


def _settings() -> VoiceRunnerSettings:
    return VoiceRunnerSettings(  # type: ignore[call-arg]
        _env_file=None,
        sarvam_api_key="sk_test",
        twilio_account_sid="AC00000000000000000000000000000000",
        twilio_auth_token="test_auth_token",
        twilio_from_number="+15005550006",
        twilio_allowed_to_numbers="+919800000001",
        public_webhook_base_url="https://abcd.ngrok-free.app",
    )


def test_arg_parser_defaults() -> None:
    args = service._build_arg_parser().parse_args([])

    assert (args.public_port, args.control_port) == (8765, 8766)


def test_refuses_to_start_outside_development(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(service, "get_voice_runner_settings", _settings)
    monkeypatch.setattr(
        service, "get_care_api_settings", lambda: _FakeCareApiSettings("production")
    )

    assert service.main([]) == 1
    assert "dev-only" in capsys.readouterr().err


def test_refuses_to_start_with_a_malformed_allowlist(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def settings() -> VoiceRunnerSettings:
        values = _settings().model_dump()
        values["twilio_allowed_to_numbers"] = "not-a-number"
        return VoiceRunnerSettings(_env_file=None, **values)  # type: ignore[call-arg]

    monkeypatch.setattr(service, "get_voice_runner_settings", settings)
    monkeypatch.setattr(
        service, "get_care_api_settings", lambda: _FakeCareApiSettings("development")
    )

    assert service.main([]) == 1
    assert "E.164" in capsys.readouterr().err


# --------------------------------------------------------------------------- #
# _run end to end: both servers come up on ephemeral ports, then shut down
# --------------------------------------------------------------------------- #


def _run_and_stop(
    monkeypatch: pytest.MonkeyPatch,
    system_url: str,
    settings: VoiceRunnerSettings,
) -> tuple[int, list[int]]:
    import asyncio

    monkeypatch.setattr(service, "get_voice_runner_settings", lambda: settings)
    monkeypatch.setattr(
        service,
        "get_care_api_settings",
        lambda: SimpleNamespace(environment="development", database_url_system=system_url),
    )
    monkeypatch.setattr(
        service,
        "get_content_service_settings",
        lambda: type("C", (), {"allow_draft_content": True})(),
    )
    real_start = service._start_server
    ports: list[int] = []

    async def start(app: object, *, port: int) -> object:
        running = await real_start(app, port=0)  # type: ignore[arg-type]
        ports.append(running.port)
        asyncio.get_running_loop().call_later(0.3, setattr, running.server, "should_exit", True)
        return running

    monkeypatch.setattr(service, "_start_server", start)
    return service.main([]), ports


def test_the_service_serves_both_ports_and_shuts_down_cleanly(
    migrated_db: str,
    system_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    del migrated_db

    code, ports = _run_and_stop(monkeypatch, system_url, _settings())

    assert code == 0
    assert len(ports) == 2
    assert "ready: allowlisted patients can be called from the dashboard" in capsys.readouterr().out


def test_the_service_starts_even_without_a_public_url_and_says_what_is_missing(
    migrated_db: str,
    system_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    del migrated_db
    values = _settings().model_dump()
    values["public_webhook_base_url"] = None
    values["twilio_account_sid"] = None
    settings = VoiceRunnerSettings(_env_file=None, **values)  # type: ignore[call-arg]

    code, _ = _run_and_stop(monkeypatch, system_url, settings)

    captured = capsys.readouterr()
    assert code == 0
    assert "PUBLIC_WEBHOOK_BASE_URL is not an https URL" in captured.err
    assert "not ready" in captured.err
    assert "TWILIO_ACCOUNT_SID" in captured.err


def test_the_sweeper_ends_a_call_left_open_past_the_cap(
    migrated_db: str,
    system_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import asyncio
    import datetime

    from care_api.db import make_engine, make_session_factory
    from care_api.db.enums import CallDisposition, LanguageCode
    from care_api.db.models import CareProgramme, Facility, Patient
    from voice_runner.persistence import open_call_attempt

    del migrated_db
    engine = make_engine(system_url)
    factory = make_session_factory(engine)
    with factory() as session:
        facility = Facility(name="Sweeper Clinic")
        session.add(facility)
        session.flush()
        patient = Patient(
            facility_id=facility.id,
            full_name="Sweeper Patient",
            phone_e164="+919800000002",
            preferred_language=LanguageCode.MARATHI,
        )
        session.add(patient)
        session.flush()
        programme = CareProgramme(
            patient_id=patient.id, starts_on="2026-09-01", ends_on="2026-10-01"
        )
        session.add(programme)
        session.commit()
        call = open_call_attempt(
            session, patient_id=patient.id, programme_id=programme.id, language=LanguageCode.MARATHI
        )
        call.started_at = datetime.datetime.now(datetime.UTC) - datetime.timedelta(minutes=11)
        session.commit()
        call_id = call.id

    async def stop(_seconds: float) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(service.asyncio, "sleep", stop)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(service._sweep_stale_calls(factory))

    from care_api.db.models import CallAttempt

    with factory() as session:
        ended = session.get(CallAttempt, call_id)
        assert ended is not None
        assert ended.disposition is CallDisposition.DISCONNECTED
        assert ended.ended_at is not None
    engine.dispose()
    assert "1 stale call" in capsys.readouterr().out
