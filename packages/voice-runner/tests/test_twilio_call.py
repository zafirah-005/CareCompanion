"""The dev-only ``voice-runner-call`` orchestration.

``_dial_and_run`` is exercised end to end against a real local uvicorn server:
a fake carrier stands in for Twilio's REST API, and the test itself plays
Twilio's part — a signed answer-webhook POST, then a real websocket carrying
Twilio's ``connected``/``start`` messages. Only the Sarvam-backed pipeline and
the Pipecat worker runner are faked. No network beyond 127.0.0.1, no DB.

``_call``'s DB wiring (seed content, demo patient, CallAttempt lifecycle) is
DB-backed and skips without Postgres, like the rest of voice-runner's suite.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import socket
import threading
import uuid
from typing import Any
from urllib.parse import urlencode
from xml.etree import ElementTree

import httpx
import pytest
import websockets
from fastapi import FastAPI
from pipecat.serializers.twilio import TwilioFrameSerializer
from pipecat.transports.websocket.fastapi import FastAPIWebsocketTransport
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import CallDisposition, LanguageCode
from care_api.db.models import CallAttempt
from providers.carrier.base import CarrierProviderError
from providers.carrier.twilio import compute_twilio_signature
from voice_runner import twilio_call
from voice_runner.config import Settings as VoiceRunnerSettings
from voice_runner.pipeline import PipelineHandle
from voice_runner.twilio_server import ANSWER_PATH, STREAM_PATH

_SID = "AC00000000000000000000000000000000"
_TOKEN = "test_auth_token"
_FROM = "+15005550006"
_TO = "+919800000001"
_PUBLIC = "https://abcd.ngrok-free.app"


def _vr_settings(**overrides: str | None) -> VoiceRunnerSettings:
    values: dict[str, str | None] = {
        "sarvam_api_key": "sk_test",
        "twilio_account_sid": _SID,
        "twilio_auth_token": _TOKEN,
        "twilio_from_number": _FROM,
        "twilio_allowed_to_numbers": _TO,
    }
    values.update(overrides)
    return VoiceRunnerSettings(_env_file=None, **values)  # type: ignore[call-arg]


class _FakeCareApiSettings:
    def __init__(self, environment: str = "development") -> None:
        self.environment = environment
        self.database_url_system = "postgresql+psycopg://unused"


class _FakeContentSettings:
    allow_draft_content = True


def _patch_settings(
    monkeypatch: pytest.MonkeyPatch,
    *,
    environment: str = "development",
    **overrides: str | None,
) -> None:
    monkeypatch.setattr(twilio_call, "get_voice_runner_settings", lambda: _vr_settings(**overrides))
    monkeypatch.setattr(
        twilio_call, "get_care_api_settings", lambda: _FakeCareApiSettings(environment)
    )
    monkeypatch.setattr(twilio_call, "get_content_service_settings", _FakeContentSettings)


_ARGV = ["--to", _TO, "--public-url", _PUBLIC]


# --------------------------------------------------------------------------- #
# _run: the refusals that happen before anything touches the DB
# --------------------------------------------------------------------------- #


def test_arg_parser_defaults() -> None:
    args = twilio_call._build_arg_parser().parse_args(_ARGV)
    assert args.language == "mr"
    assert args.port == 8765
    assert args.answer_timeout == 120.0


@pytest.mark.parametrize(
    "missing",
    ["sarvam_api_key", "twilio_account_sid", "twilio_auth_token", "twilio_from_number"],
)
def test_refuses_when_a_setting_is_missing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], missing: str
) -> None:
    _patch_settings(monkeypatch, **{missing: None})
    assert twilio_call.main(_ARGV) == 1
    assert missing.upper() in capsys.readouterr().err


@pytest.mark.parametrize("public_url", [None, "http://abcd.ngrok-free.app"])
def test_refuses_without_an_https_public_url(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], public_url: str | None
) -> None:
    _patch_settings(monkeypatch, public_webhook_base_url=public_url)
    argv = ["--to", _TO] if public_url is None else ["--to", _TO, "--public-url", public_url]
    assert twilio_call.main(argv) == 1
    assert "PUBLIC_WEBHOOK_BASE_URL" in capsys.readouterr().err


def test_public_url_falls_back_to_the_env_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_settings(monkeypatch, public_webhook_base_url=_PUBLIC)
    seen: dict[str, str] = {}

    async def fake_call(args: argparse.Namespace, *rest: Any) -> int:
        seen["public_url"] = args.public_url
        return 0

    monkeypatch.setattr(twilio_call, "_call", fake_call)

    assert twilio_call.main(["--to", _TO]) == 0
    assert seen["public_url"] == _PUBLIC


def test_refuses_outside_development(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _patch_settings(monkeypatch, environment="production")
    assert twilio_call.main(_ARGV) == 1
    assert "dev-only" in capsys.readouterr().err


def test_refuses_a_malformed_allowlist(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _patch_settings(monkeypatch, twilio_allowed_to_numbers="98000 00001")
    assert twilio_call.main(_ARGV) == 1
    assert "E.164" in capsys.readouterr().err


@pytest.mark.parametrize("allowlist", [None, "+919800000002"])
def test_refuses_a_to_number_not_on_the_allowlist(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    allowlist: str | None,
) -> None:
    _patch_settings(monkeypatch, twilio_allowed_to_numbers=allowlist)

    async def must_not_run(*args: Any, **kwargs: Any) -> int:
        raise AssertionError("_call must not run for a non-allowlisted number")

    monkeypatch.setattr(twilio_call, "_call", must_not_run)

    assert twilio_call.main(_ARGV) == 1
    assert "TWILIO_ALLOWED_TO_NUMBERS" in capsys.readouterr().err


def test_hands_off_to_call_and_closes_the_carrier(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_settings(monkeypatch)
    seen: dict[str, Any] = {}

    async def fake_call(args: argparse.Namespace, carrier: Any, *rest: Any) -> int:
        seen["to"] = args.to
        seen["carrier"] = carrier
        return 0

    monkeypatch.setattr(twilio_call, "_call", fake_call)

    assert twilio_call.main(_ARGV) == 0
    assert seen["to"] == _TO
    assert seen["carrier"]._client.is_closed


# --------------------------------------------------------------------------- #
# The local server
# --------------------------------------------------------------------------- #


def test_start_server_fails_cleanly_on_a_port_in_use() -> None:
    blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    blocker.bind(("127.0.0.1", 0))
    blocker.listen()
    port = blocker.getsockname()[1]
    try:
        with pytest.raises(OSError):
            asyncio.run(twilio_call._start_server(FastAPI(), port=port))
    finally:
        blocker.close()


def test_start_and_stop_server() -> None:
    app = FastAPI()

    @app.get("/ping")
    async def ping() -> dict[str, str]:
        return {"ok": "yes"}

    async def scenario() -> None:
        running = await twilio_call._start_server(app, port=0)
        async with httpx.AsyncClient() as client:
            response = await client.get(f"http://127.0.0.1:{running.port}/ping")
        assert response.json() == {"ok": "yes"}
        await twilio_call._stop_server(running)
        assert running.task.done()

    asyncio.run(scenario())


def test_build_twilio_transport_uses_the_twilio_serializer_with_auto_hang_up() -> None:
    transport = twilio_call.build_twilio_transport(
        object(),  # type: ignore[arg-type]
        stream_sid="MZ1",
        call_sid="CA1",
        account_sid=_SID,
        auth_token=_TOKEN,
    )
    assert isinstance(transport, FastAPIWebsocketTransport)
    serializer = transport._params.serializer
    assert isinstance(serializer, TwilioFrameSerializer)
    assert serializer._params.auto_hang_up
    assert transport._params.add_wav_header is False


# --------------------------------------------------------------------------- #
# _dial_and_run: end to end over 127.0.0.1
# --------------------------------------------------------------------------- #


class _FakeCarrier:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.dialled = threading.Event()
        self.calls: list[tuple[str, str]] = []

    def place_call(self, to_number: str, *, on_answer_webhook_url: str) -> str:
        self.calls.append((to_number, on_answer_webhook_url))
        if self.fail:
            raise CarrierProviderError("Twilio returned HTTP 400 (code=21219)")
        self.dialled.set()
        return "CA1"


class _FakeWorkerRunner:
    def __init__(self, *, handle_sigint: bool) -> None:
        assert handle_sigint is False  # uvicorn owns signals in this process

    async def add_workers(self, worker: object) -> None:
        del worker

    async def run(self) -> None:
        return None


class _FakeCall:
    id = uuid.uuid4()


class _Recorded:
    def __init__(self) -> None:
        self.dispositions: list[CallDisposition] = []
        self.carrier_ids: list[str] = []
        self.pipeline_kwargs: dict[str, Any] | None = None


@pytest.fixture
def recorded(monkeypatch: pytest.MonkeyPatch) -> _Recorded:
    rec = _Recorded()
    monkeypatch.setattr(
        twilio_call.persistence,
        "set_disposition",
        lambda session, call, disposition: rec.dispositions.append(disposition),
    )
    monkeypatch.setattr(
        twilio_call.persistence,
        "set_carrier_call_id",
        lambda session, call, sid: rec.carrier_ids.append(sid),
    )

    def fake_build_pipeline(**kwargs: Any) -> PipelineHandle:
        rec.pipeline_kwargs = kwargs
        return PipelineHandle(worker=object(), call_attempt_id=_FakeCall.id)  # type: ignore[arg-type]

    monkeypatch.setattr(twilio_call, "build_pipeline", fake_build_pipeline)
    monkeypatch.setattr(twilio_call, "WorkerRunner", _FakeWorkerRunner)
    return rec


def _args(*, answer_timeout: float = 10.0) -> argparse.Namespace:
    return argparse.Namespace(
        to=_TO, public_url=_PUBLIC, port=0, answer_timeout=answer_timeout, language="mr"
    )


async def _dial(carrier: _FakeCarrier, args: argparse.Namespace) -> int:
    return await twilio_call._dial_and_run(
        args,
        carrier,  # type: ignore[arg-type]
        call=_FakeCall(),  # type: ignore[arg-type]
        session=object(),  # type: ignore[arg-type]
        pipeline_kwargs={"call_attempt_id": _FakeCall.id, "audio_sample_rate": 8000},
        account_sid=_SID,
        auth_token=_TOKEN,
    )


async def _play_twilio(port: int) -> None:
    """What Twilio does once the callee answers: fetch the answer URL (signed
    for the *public* URL), then open the stream it names with its token."""
    params = {"CallSid": "CA1", "AccountSid": _SID, "To": _TO, "From": _FROM}
    signature = compute_twilio_signature(_TOKEN, _PUBLIC + ANSWER_PATH, params)
    async with httpx.AsyncClient() as client:
        response = await client.post(
            f"http://127.0.0.1:{port}{ANSWER_PATH}",
            content=urlencode(params),
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Twilio-Signature": signature,
            },
        )
    assert response.status_code == 200
    parameter = ElementTree.fromstring(response.text).find("./Connect/Stream/Parameter")
    assert parameter is not None
    token = parameter.get("value")

    async with websockets.connect(f"ws://127.0.0.1:{port}{STREAM_PATH}") as ws:
        await ws.send(json.dumps({"event": "connected", "protocol": "Call"}))
        await ws.send(
            json.dumps(
                {
                    "event": "start",
                    "streamSid": "MZ1",
                    "start": {
                        "streamSid": "MZ1",
                        "callSid": "CA1",
                        "customParameters": {"token": token},
                    },
                }
            )
        )
        with pytest.raises(websockets.ConnectionClosed):
            await ws.recv()


def _capture_port(monkeypatch: pytest.MonkeyPatch) -> asyncio.Future[int]:
    """Exposes the ephemeral port _start_server picked, so the test can reach it."""
    real_start = twilio_call._start_server
    port_box: dict[str, asyncio.Future[int]] = {}

    async def start(app: FastAPI, *, port: int) -> Any:
        running = await real_start(app, port=port)
        port_box["future"].set_result(running.port)
        return running

    monkeypatch.setattr(twilio_call, "_start_server", start)

    loop_future: asyncio.Future[int] = asyncio.get_running_loop().create_future()
    port_box["future"] = loop_future
    return loop_future


def test_dial_and_run_places_the_call_and_runs_the_pipeline_on_the_stream(
    monkeypatch: pytest.MonkeyPatch, recorded: _Recorded
) -> None:
    carrier = _FakeCarrier()

    async def scenario() -> int:
        port_future = _capture_port(monkeypatch)
        dial = asyncio.create_task(_dial(carrier, _args()))
        port = await port_future
        while not carrier.dialled.is_set():
            await asyncio.sleep(0.01)
        await _play_twilio(port)
        return await dial

    assert asyncio.run(scenario()) == 0
    assert carrier.calls == [(_TO, _PUBLIC + ANSWER_PATH)]
    assert recorded.carrier_ids == ["CA1"]
    assert recorded.dispositions == []
    assert recorded.pipeline_kwargs is not None
    assert isinstance(recorded.pipeline_kwargs["transport"], FastAPIWebsocketTransport)
    assert recorded.pipeline_kwargs["audio_sample_rate"] == 8000
    assert recorded.pipeline_kwargs["call_attempt_id"] == _FakeCall.id


def test_dial_and_run_records_unreachable_when_twilio_refuses(
    recorded: _Recorded, capsys: pytest.CaptureFixture[str]
) -> None:
    assert asyncio.run(_dial(_FakeCarrier(fail=True), _args())) == 1
    assert recorded.dispositions == [CallDisposition.UNREACHABLE]
    assert recorded.carrier_ids == []
    assert "21219" in capsys.readouterr().err


def test_dial_and_run_records_no_answer_when_no_stream_arrives(
    recorded: _Recorded, capsys: pytest.CaptureFixture[str]
) -> None:
    assert asyncio.run(_dial(_FakeCarrier(), _args(answer_timeout=0.05))) == 1
    assert recorded.carrier_ids == ["CA1"]
    assert recorded.dispositions == [CallDisposition.NO_ANSWER]
    assert "ngrok" in capsys.readouterr().err


# --------------------------------------------------------------------------- #
# _call: DB wiring (skips without Postgres)
# --------------------------------------------------------------------------- #


def test_call_seeds_a_demo_patient_and_opens_then_closes_the_attempt(
    monkeypatch: pytest.MonkeyPatch, migrated_db: str, db_session: Session, system_url: str
) -> None:
    del migrated_db
    _patch_settings(monkeypatch)
    care_api_settings = _FakeCareApiSettings()
    care_api_settings.database_url_system = system_url
    monkeypatch.setattr(twilio_call, "get_care_api_settings", lambda: care_api_settings)
    seen: dict[str, Any] = {}

    async def fake_dial_and_run(
        args: argparse.Namespace, carrier: Any, *, call: CallAttempt, **kwargs: Any
    ) -> int:
        seen["call_id"] = call.id
        seen["kwargs"] = kwargs
        return 0

    monkeypatch.setattr(twilio_call, "_dial_and_run", fake_dial_and_run)

    assert twilio_call.main([*_ARGV, "--language", "hi"]) == 0

    call = db_session.execute(
        select(CallAttempt).where(CallAttempt.id == seen["call_id"])
    ).scalar_one()
    assert call.language_used == LanguageCode.HINDI
    assert call.purpose == "morning_checkin"
    assert call.ended_at is not None  # closed even though the call ran elsewhere
    pipeline_kwargs = seen["kwargs"]["pipeline_kwargs"]
    assert pipeline_kwargs["call_attempt_id"] == call.id
    assert pipeline_kwargs["audio_sample_rate"] == twilio_call.TELEPHONY_SAMPLE_RATE
    assert pipeline_kwargs["keypad_menu"] is True  # CV-10: a phone has a keypad
    assert seen["kwargs"]["account_sid"] == _SID
