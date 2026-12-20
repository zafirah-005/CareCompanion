"""The long-running, **dev-only** call service behind the dashboard's
"Generate call" button.

``voice_runner.twilio_call`` rings one throwaway demo patient and exits. This
module is the same machinery as a process that stays up: care-api asks it to
call a patient it has already checked (active programme, voice-contact
consent), and it opens the ``CallAttempt``, dials, and runs the pipeline when
Twilio's media stream arrives — for any number of calls, one at a time per
patient.

Two HTTP surfaces, deliberately on two ports (see ``voice_runner.service``):

- the **public** app (``twilio_server.create_registry_app``) is what the ngrok
  tunnel forwards to — only Twilio's signed answer webhook and the token-gated
  media stream, nothing that can start a call;
- the **control** app (``create_control_app`` below) starts a call, is bound to
  127.0.0.1 and is never put behind the tunnel.

The dev-only guards live in ``providers.carrier.twilio.TwilioCarrierProvider``
(development only, allowlisted numbers only, no recording) and are not
repeated here; this module adds only what a service needs on top.
"""

from __future__ import annotations

import asyncio
import secrets
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

import aiohttp
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import JSONResponse
from pipecat.workers.runner import WorkerRunner
from pydantic import BaseModel
from sqlalchemy.orm import Session

from care_api.config import Settings as CareApiSettings
from care_api.db.enums import CallDisposition, ProgrammeStatus
from care_api.db.models import CallAttempt, CareProgramme, Patient
from content_service.config import Settings as ContentServiceSettings
from dialogue_engine.checkin import CheckInKind
from providers.asr.sarvam import SarvamASRProvider
from providers.carrier.base import CarrierProviderError
from voice_runner import persistence
from voice_runner.config import Settings as VoiceRunnerSettings
from voice_runner.pipeline import build_pipeline
from voice_runner.twilio_call import TELEPHONY_SAMPLE_RATE, build_twilio_transport
from voice_runner.twilio_server import (
    CallRegistry,
    StreamBinding,
    answer_url_for,
    status_url_for,
)

#: Seconds to wait for Twilio's media stream before recording ``no_answer``.
ANSWER_TIMEOUT_S = 120.0

#: A call still open after this long is ended as ``disconnected`` (safety net).
MAX_CALL_S = 600.0

#: Twilio ``CallStatus`` values that mean the line is gone.
_ENDED_STATUSES = frozenset({"completed", "busy", "no-answer", "failed", "canceled"})

#: What the dashboard sees while a call is in flight.
STATUS_CALLING = "calling"


class CallRefused(Exception):
    """A call that was not placed, with the HTTP status to report and a
    message that is safe to show an operator (never the dialled number)."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


@dataclass(frozen=True)
class CallStarted:
    call_id: uuid.UUID
    carrier_call_id: str
    status: str


class Carrier(Protocol):
    """The slice of ``TwilioCarrierProvider`` the service uses."""

    def allows(self, to_number: str) -> bool: ...  # pragma: no cover - Protocol stub body

    def place_call(  # pragma: no cover - Protocol stub body
        self,
        to_number: str,
        *,
        on_answer_webhook_url: str,
        status_callback_url: str | None = None,
    ) -> str: ...


#: (websocket, stream_sid, call_sid, call, session) -> runs the pipeline to the end.
StreamRunner = Callable[[WebSocket, str, str, CallAttempt, Session], Awaitable[None]]


class CallService:
    def __init__(
        self,
        *,
        carrier: Carrier | None,
        registry: CallRegistry,
        settings: VoiceRunnerSettings,
        care_api_settings: CareApiSettings,
        content_settings: ContentServiceSettings,
        session_factory: Callable[[], Session],
        stream_runner: StreamRunner | None = None,
        answer_timeout_s: float = ANSWER_TIMEOUT_S,
        max_call_s: float = MAX_CALL_S,
    ) -> None:
        self._carrier = carrier
        self._registry = registry
        self._settings = settings
        self._care_api_settings = care_api_settings
        self._content_settings = content_settings
        self._session_factory = session_factory
        self._stream_runner = stream_runner or self._run_twilio_pipeline
        self._answer_timeout_s = answer_timeout_s
        self._max_call_s = max_call_s
        #: patient id -> the call in flight, so a double-click can't ring twice.
        self._active: dict[uuid.UUID, uuid.UUID] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def missing_settings(self) -> list[str]:
        """Names of the .env values this service cannot place a call without."""
        s = self._settings
        missing = [
            name.upper()
            for name in (
                "sarvam_api_key",
                "twilio_account_sid",
                "twilio_auth_token",
                "twilio_from_number",
                "twilio_allowed_to_numbers",
            )
            if not getattr(s, name)
        ]
        if not (s.public_webhook_base_url or "").startswith("https://"):
            missing.append("PUBLIC_WEBHOOK_BASE_URL (https)")
        return missing

    async def start_call(self, *, patient_id: uuid.UUID, programme_id: uuid.UUID) -> CallStarted:
        missing = self.missing_settings()
        if missing or self._carrier is None:
            raise CallRefused(
                503, f"voice-runner is not set up to call; fill in .env: {', '.join(missing)}"
            )
        if patient_id in self._active:
            raise CallRefused(409, "a call to this patient is already in progress")
        self._active[patient_id] = uuid.uuid4()  # placeholder until the attempt exists
        session = self._session_factory()
        try:
            started = await self._place(session, patient_id=patient_id, programme_id=programme_id)
        except BaseException:
            self._active.pop(patient_id, None)
            session.close()
            raise
        return started

    async def _place(
        self, session: Session, *, patient_id: uuid.UUID, programme_id: uuid.UUID
    ) -> CallStarted:
        assert self._carrier is not None
        patient = session.get(Patient, patient_id)
        programme = session.get(CareProgramme, programme_id)
        if patient is None or programme is None or programme.patient_id != patient.id:
            raise CallRefused(404, "patient or programme not found")
        if programme.status is not ProgrammeStatus.ACTIVE:
            raise CallRefused(409, "this patient's programme is not active")
        if not self._carrier.allows(patient.phone_e164):
            raise CallRefused(
                403,
                "this patient's number is not in TWILIO_ALLOWED_TO_NUMBERS "
                "(dev calling only rings numbers you have allowlisted)",
            )

        call = persistence.open_call_attempt(
            session,
            patient_id=patient.id,
            programme_id=programme.id,
            language=patient.preferred_language,
            purpose=CheckInKind.MORNING.value,
        )
        self._active[patient_id] = call.id
        binding = StreamBinding(token=secrets.token_urlsafe(32))
        stream_started = asyncio.Event()
        call_finished = asyncio.Event()
        line_ended = asyncio.Event()  # Twilio says the call is over
        ended_status: list[str] = []
        runs: list[asyncio.Future[None]] = []

        def stop_pipeline() -> None:
            for run in runs:
                run.cancel()

        async def on_stream(websocket: WebSocket, stream_sid: str, call_sid: str) -> None:
            stream_started.set()
            run = asyncio.ensure_future(
                self._stream_runner(websocket, stream_sid, call_sid, call, session)
            )
            runs.append(run)
            try:
                # wait(), not await: stopping the pipeline from outside must end
                # this quietly, while cancelling *this* task still propagates.
                await asyncio.wait([run])
                if not run.cancelled():
                    run.result()
            finally:
                run.cancel()
                call_finished.set()

        async def on_status(call_status: str) -> None:
            if call_status in _ENDED_STATUSES:
                ended_status.append(call_status)
                line_ended.set()
                stop_pipeline()

        self._registry.register(binding, on_stream, on_status)
        public_url = self._settings.public_webhook_base_url or ""
        try:
            call_sid = await asyncio.to_thread(
                self._carrier.place_call,
                patient.phone_e164,
                on_answer_webhook_url=answer_url_for(public_url),
                status_callback_url=status_url_for(public_url),
            )
        except CarrierProviderError:
            # CM-07: the attempt still gets a disposition.
            self._registry.remove(binding)
            persistence.set_disposition(session, call, CallDisposition.UNREACHABLE)
            persistence.close_call_attempt(session, call)
            raise CallRefused(502, "the carrier refused the call") from None

        binding.call_sid = call_sid
        persistence.set_carrier_call_id(session, call, call_sid)
        task = asyncio.create_task(
            self._supervise(
                call=call,
                session=session,
                binding=binding,
                stream_started=stream_started,
                call_finished=call_finished,
                line_ended=line_ended,
                ended_status=ended_status,
                stop_pipeline=stop_pipeline,
            )
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return CallStarted(call_id=call.id, carrier_call_id=call_sid, status=STATUS_CALLING)

    async def _supervise(
        self,
        *,
        call: CallAttempt,
        session: Session,
        binding: StreamBinding,
        stream_started: asyncio.Event,
        call_finished: asyncio.Event,
        line_ended: asyncio.Event,
        ended_status: list[str],
        stop_pipeline: Callable[[], None],
    ) -> None:
        """Owns the attempt from dial to hang-up. Whatever ends the call — the
        script finishing, the patient hanging up, Twilio's status callback, or
        the 10-minute cap — the attempt gets a disposition and an end time, and
        answers already saved are kept."""
        try:
            started_waiter = asyncio.ensure_future(stream_started.wait())
            ended_waiter = asyncio.ensure_future(line_ended.wait())
            try:
                await asyncio.wait(
                    [started_waiter, ended_waiter],
                    timeout=self._answer_timeout_s,
                    return_when=asyncio.FIRST_COMPLETED,
                )
            finally:
                started_waiter.cancel()
                ended_waiter.cancel()
            if not stream_started.is_set():
                # Never connected: Twilio's reason if it gave one, else no answer.
                unreachable = bool(ended_status) and ended_status[0] in ("failed", "canceled")
                persistence.set_disposition(
                    session,
                    call,
                    CallDisposition.UNREACHABLE if unreachable else CallDisposition.NO_ANSWER,
                )
                return
            try:
                await asyncio.wait_for(call_finished.wait(), timeout=self._max_call_s)
                persistence.finalise_disposition(session, call)
            except TimeoutError:
                # Safety net: a call still open after the cap is cut off.
                stop_pipeline()
                persistence.set_disposition(session, call, CallDisposition.DISCONNECTED)
        finally:
            if stream_started.is_set():
                # Whatever ended the call, answers it saved get their alerts.
                persistence.raise_call_alerts(
                    session, patient_id=call.patient_id, call_id=call.id
                )
            self._registry.remove(binding)
            self._active.pop(call.patient_id, None)
            persistence.close_call_attempt(session, call)
            session.close()

    async def _run_twilio_pipeline(
        self,
        websocket: WebSocket,
        stream_sid: str,
        call_sid: str,
        call: CallAttempt,
        session: Session,
    ) -> None:
        sarvam_api_key = self._settings.sarvam_api_key
        assert sarvam_api_key is not None  # missing_settings() checked it
        patient = session.get(Patient, call.patient_id)
        assert patient is not None
        asr_provider = SarvamASRProvider(sarvam_api_key)
        try:
            async with aiohttp.ClientSession() as http_session:
                transport = build_twilio_transport(
                    websocket,
                    stream_sid=stream_sid,
                    call_sid=call_sid,
                    account_sid=self._settings.twilio_account_sid or "",
                    auth_token=self._settings.twilio_auth_token or "",
                )
                handle = build_pipeline(
                    transport=transport,
                    session=session,
                    asr_provider=asr_provider,
                    sarvam_api_key=sarvam_api_key,
                    aiohttp_session=http_session,
                    patient_id=patient.id,
                    programme_id=call.programme_id,
                    patient_name=patient.full_name,
                    language=patient.preferred_language,
                    environment=self._care_api_settings.environment,
                    allow_draft_content=self._content_settings.allow_draft_content,
                    call_attempt_id=call.id,
                    audio_sample_rate=TELEPHONY_SAMPLE_RATE,
                    # CV-10: a phone has a keypad.
                    keypad_menu=True,
                    cancel_on_disconnect=True,
                )
                runner = WorkerRunner(handle_sigint=False)
                await runner.add_workers(handle.worker)
                await runner.run()
        finally:
            asr_provider.close()

    async def wait_for_calls(self) -> None:
        """Lets a test (or a clean shutdown) wait for every supervised call."""
        if self._tasks:
            await asyncio.gather(*self._tasks)


class StartCallRequest(BaseModel):
    patient_id: uuid.UUID
    programme_id: uuid.UUID


class StartCallResponse(BaseModel):
    call_id: uuid.UUID
    carrier_call_id: str
    status: str


def create_control_app(service: CallService) -> FastAPI:
    """The loopback-only app care-api calls. Never reachable through the tunnel."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    async def healthz() -> dict[str, object]:
        missing = service.missing_settings()
        return {"ready": not missing, "missing": missing}

    @app.post("/calls", status_code=201, response_model=StartCallResponse)
    async def start_call(body: StartCallRequest) -> StartCallResponse:
        started = await service.start_call(
            patient_id=body.patient_id, programme_id=body.programme_id
        )
        return StartCallResponse(
            call_id=started.call_id,
            carrier_call_id=started.carrier_call_id,
            status=started.status,
        )

    @app.exception_handler(CallRefused)
    async def refused(request: Request, exc: CallRefused) -> JSONResponse:
        del request
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    return app
