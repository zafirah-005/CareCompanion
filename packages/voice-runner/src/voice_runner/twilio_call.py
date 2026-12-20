"""``uv run voice-runner-call`` — ring your own verified phone through Twilio.

**Dev-only.** Twilio has no India region, so this never carries a real
patient: it always creates a throwaway ``--demo`` patient, and
``providers.carrier.twilio.TwilioCarrierProvider`` refuses to run outside
``development`` or to dial anything not in ``TWILIO_ALLOWED_TO_NUMBERS``. See
README.md for the ngrok setup and what to say.

Order of operations: seed content, create the demo patient, open the
CallAttempt, start the local webhook server, dial, then wait for Twilio's media
stream and run the same pipeline the local-mic demo runs, over the phone line.
"""

from __future__ import annotations

import argparse
import asyncio
import secrets
import socket
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import aiohttp
import uvicorn
from fastapi import FastAPI, WebSocket
from pipecat.serializers.twilio import TwilioFrameSerializer
from pipecat.transports.websocket.fastapi import (
    FastAPIWebsocketParams,
    FastAPIWebsocketTransport,
)
from pipecat.workers.runner import WorkerRunner
from sqlalchemy.orm import Session

from care_api.config import Settings as CareApiSettings
from care_api.config import get_settings as get_care_api_settings
from care_api.db import make_engine, make_session_factory
from care_api.db.enums import CallDisposition, LanguageCode
from care_api.db.models import CallAttempt
from content_service.config import Settings as ContentServiceSettings
from content_service.config import get_settings as get_content_service_settings
from content_service.seed.run import seed_all
from dialogue_engine.checkin import CheckInKind
from providers.asr.sarvam import SarvamASRProvider
from providers.carrier.base import CarrierProviderError
from providers.carrier.twilio import (
    TwilioCarrierProvider,
    TwilioDevOnlyError,
    parse_allowed_numbers,
)
from voice_runner import demo, persistence
from voice_runner.config import Settings as VoiceRunnerSettings
from voice_runner.config import get_settings as get_voice_runner_settings
from voice_runner.pipeline import build_pipeline
from voice_runner.twilio_server import StreamBinding, answer_url_for, create_app

#: Twilio media streams are 8 kHz mu-law; running the pipeline at 8 kHz avoids
#: an up/down resample for no information gain (the bake-off measured 8 kHz).
TELEPHONY_SAMPLE_RATE = 8000
_SERVER_START_TIMEOUT_S = 10.0


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="voice-runner-call", description=__doc__)
    parser.add_argument(
        "--to", required=True, help="E.164 number to ring; must be in TWILIO_ALLOWED_TO_NUMBERS"
    )
    parser.add_argument(
        "--public-url",
        default=None,
        help="the https URL ngrok forwards to --port, e.g. https://abcd.ngrok-free.app "
        "(default: PUBLIC_WEBHOOK_BASE_URL from .env)",
    )
    parser.add_argument("--language", choices=[lang.value for lang in LanguageCode], default="mr")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--answer-timeout",
        type=float,
        default=120.0,
        help="seconds to wait for Twilio's media stream before recording no_answer",
    )
    return parser


def build_twilio_transport(
    websocket: WebSocket,
    *,
    stream_sid: str,
    call_sid: str,
    account_sid: str,
    auth_token: str,
) -> FastAPIWebsocketTransport:
    # auto_hang_up (the serializer's default): the pipeline's EndFrame hangs up
    # the real call via Twilio's REST API, so the phone doesn't sit open.
    serializer = TwilioFrameSerializer(
        stream_sid=stream_sid,
        call_sid=call_sid,
        account_sid=account_sid,
        auth_token=auth_token,
    )
    return FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            add_wav_header=False,
            serializer=serializer,
        ),
    )


@dataclass
class _RunningServer:
    server: uvicorn.Server
    task: asyncio.Task[None]
    port: int


async def _start_server(app: FastAPI, *, port: int) -> _RunningServer:
    # Bind the socket ourselves: a port already in use then fails here as a
    # plain OSError, instead of uvicorn calling sys.exit() inside a task.
    # No SO_REUSEADDR: on Windows it would let this silently share a port
    # another process is already listening on.
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))
    except OSError:
        sock.close()
        raise
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    task = asyncio.create_task(server.serve(sockets=[sock]))

    async def started() -> None:
        while not server.started:
            await asyncio.sleep(0.02)

    await asyncio.wait_for(started(), timeout=_SERVER_START_TIMEOUT_S)
    return _RunningServer(server=server, task=task, port=sock.getsockname()[1])


async def _stop_server(running: _RunningServer) -> None:
    running.server.should_exit = True
    await running.task


def _missing_settings(settings: VoiceRunnerSettings) -> list[str]:
    names = (
        "sarvam_api_key",
        "twilio_account_sid",
        "twilio_auth_token",
        "twilio_from_number",
    )
    return [name.upper() for name in names if not getattr(settings, name)]


async def _run(args: argparse.Namespace) -> int:
    care_api_settings = get_care_api_settings()
    settings = get_voice_runner_settings()
    content_service_settings = get_content_service_settings()

    missing = _missing_settings(settings)
    if missing:
        print(f"not set (check .env at the repo root): {', '.join(missing)}", file=sys.stderr)
        return 1
    args.public_url = args.public_url or settings.public_webhook_base_url
    if not args.public_url or not args.public_url.startswith("https://"):
        print(
            "need the https ngrok URL: pass --public-url or set PUBLIC_WEBHOOK_BASE_URL",
            file=sys.stderr,
        )
        return 1
    try:
        carrier = TwilioCarrierProvider(
            settings.twilio_account_sid or "",
            settings.twilio_auth_token or "",
            settings.twilio_from_number or "",
            environment=care_api_settings.environment,
            allowed_to_numbers=parse_allowed_numbers(settings.twilio_allowed_to_numbers),
        )
    except (TwilioDevOnlyError, ValueError) as exc:
        print(f"refusing to start: {exc}", file=sys.stderr)
        return 1

    try:
        if not carrier.allows(args.to):
            print(
                "refusing to dial --to: add it to TWILIO_ALLOWED_TO_NUMBERS in .env "
                "(your own Twilio-verified number only)",
                file=sys.stderr,
            )
            return 1
        return await _call(args, carrier, settings, care_api_settings, content_service_settings)
    finally:
        carrier.close()


async def _call(
    args: argparse.Namespace,
    carrier: TwilioCarrierProvider,
    settings: VoiceRunnerSettings,
    care_api_settings: CareApiSettings,
    content_service_settings: ContentServiceSettings,
) -> int:
    assert settings.sarvam_api_key is not None
    # DB-05: care_system (BYPASSRLS) — same role and reason as voice_runner.cli.
    engine = make_engine(care_api_settings.database_url_system)
    session = make_session_factory(engine)()
    asr_provider = SarvamASRProvider(settings.sarvam_api_key)
    try:
        seed_all(session)
        session.commit()
        demo_patient = demo.seed_demo_patient(session, language=LanguageCode(args.language))
        call = persistence.open_call_attempt(
            session,
            patient_id=demo_patient.patient.id,
            programme_id=demo_patient.programme.id,
            language=demo_patient.patient.preferred_language,
            purpose=CheckInKind.MORNING.value,
        )
        print(f"call_attempt: {call.id}")
        try:
            async with aiohttp.ClientSession() as http_session:
                return await _dial_and_run(
                    args,
                    carrier,
                    call=call,
                    session=session,
                    pipeline_kwargs={
                        "session": session,
                        "asr_provider": asr_provider,
                        "sarvam_api_key": settings.sarvam_api_key,
                        "aiohttp_session": http_session,
                        "patient_id": demo_patient.patient.id,
                        "programme_id": demo_patient.programme.id,
                        "patient_name": demo_patient.patient.full_name,
                        "language": demo_patient.patient.preferred_language,
                        "environment": care_api_settings.environment,
                        "allow_draft_content": content_service_settings.allow_draft_content,
                        "call_attempt_id": call.id,
                        "audio_sample_rate": TELEPHONY_SAMPLE_RATE,
                        # CV-10: a phone has a keypad.
                        "keypad_menu": True,
                        "cancel_on_disconnect": True,
                    },
                    account_sid=settings.twilio_account_sid or "",
                    auth_token=settings.twilio_auth_token or "",
                )
        finally:
            persistence.close_call_attempt(session, call)
    finally:
        asr_provider.close()
        session.close()
        engine.dispose()


async def _dial_and_run(
    args: argparse.Namespace,
    carrier: TwilioCarrierProvider,
    *,
    call: CallAttempt,
    session: Session,
    pipeline_kwargs: dict[str, Any],
    account_sid: str,
    auth_token: str,
) -> int:
    binding = StreamBinding(token=secrets.token_urlsafe(32))
    stream_started = asyncio.Event()
    call_finished = asyncio.Event()

    async def on_stream(websocket: WebSocket, stream_sid: str, call_sid: str) -> None:
        stream_started.set()
        try:
            transport = build_twilio_transport(
                websocket,
                stream_sid=stream_sid,
                call_sid=call_sid,
                account_sid=account_sid,
                auth_token=auth_token,
            )
            handle = build_pipeline(transport=transport, **pipeline_kwargs)
            runner = WorkerRunner(handle_sigint=False)
            await runner.add_workers(handle.worker)
            await runner.run()
        finally:
            call_finished.set()

    app = create_app(
        auth_token=auth_token,
        public_base_url=args.public_url,
        binding=binding,
        on_stream=on_stream,
    )
    running = await _start_server(app, port=args.port)
    try:
        print(f"webhook server on 127.0.0.1:{running.port} — dialling the allowlisted number")
        try:
            call_sid = await asyncio.to_thread(
                carrier.place_call, args.to, on_answer_webhook_url=answer_url_for(args.public_url)
            )
        except CarrierProviderError as exc:
            print(f"Twilio refused the call: {exc}", file=sys.stderr)
            # CM-07: the attempt still gets a disposition.
            persistence.set_disposition(session, call, CallDisposition.UNREACHABLE)
            return 1
        binding.call_sid = call_sid
        persistence.set_carrier_call_id(session, call, call_sid)
        print("Ringing. On a trial account, press any key when Twilio asks.")

        try:
            await asyncio.wait_for(stream_started.wait(), timeout=args.answer_timeout)
        except TimeoutError:
            print(
                f"no media stream within {args.answer_timeout:.0f}s — not answered, "
                "trial-account key not pressed, or --public-url isn't the live ngrok URL",
                file=sys.stderr,
            )
            persistence.set_disposition(session, call, CallDisposition.NO_ANSWER)
            return 1
        await call_finished.wait()
        return 0
    finally:
        await _stop_server(running)


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    return asyncio.run(_run(args))


if __name__ == "__main__":  # pragma: no cover - exercised via the console script
    raise SystemExit(main())
