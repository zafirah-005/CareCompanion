"""The two HTTP endpoints a Twilio call needs — **dev-only**, see
``providers.carrier.twilio`` for why Twilio never carries a real patient.

architecture.md "Anatomy of a call" step 3: the carrier places the call, and
the answer webhook returns a stream instruction pointing at a voice-runner
websocket.

- ``POST /carrier/twilio/answer`` — Twilio fetches this when the callee
  answers. Rejected unless ``X-Twilio-Signature`` is valid for the *public*
  (ngrok) URL and the ``CallSid`` is the one call this process placed. Returns
  ``<Connect><Stream>`` TwiML carrying a one-time token.
- ``POST /carrier/twilio/status`` — Twilio's call-ended callback (completed,
  busy, no-answer, failed, canceled). Same signature check; tells the call's
  owner the line is gone so it can finish the attempt even if no stream ever
  opened or the stream close was missed.
- ``WS /carrier/twilio/stream`` — Twilio's media stream. Rejected unless the
  opening ``start`` message is Twilio's, carries that token and the same
  ``CallSid``, and the token hasn't already been used. Only then does it hand
  the socket to the caller's pipeline.

``create_app`` serves the one call the CLI places. ``create_registry_app``
serves any number of concurrent calls through the same two endpoints — the
long-running ``voice-runner-serve`` process — looking each request up in a
:class:`CallRegistry` by ``CallSid`` (answer) or one-time token (stream); every
check above is unchanged.
"""

from __future__ import annotations

import hmac
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlsplit
from xml.etree import ElementTree

from fastapi import FastAPI, Request, Response, WebSocket
from pipecat.runner.utils import parse_telephony_websocket
from starlette.websockets import WebSocketState

from providers.carrier.twilio import is_valid_twilio_signature

ANSWER_PATH = "/carrier/twilio/answer"
STREAM_PATH = "/carrier/twilio/stream"
STATUS_PATH = "/carrier/twilio/status"
TOKEN_PARAMETER = "token"

#: RFC 6455 "policy violation" — the close code for a rejected stream.
_WS_POLICY_VIOLATION = 1008

#: (websocket, stream_sid, call_sid) -> runs the call to completion.
StreamHandler = Callable[[WebSocket, str, str], Awaitable[None]]


#: (twilio CallStatus) -> called when Twilio says the call has ended.
StatusHandler = Callable[[str], Awaitable[None]]


@dataclass
class StreamBinding:
    """Ties the one call this process placed to the one stream it will accept."""

    token: str
    call_sid: str | None = None  # set as soon as the carrier returns it
    claimed: bool = False


@dataclass
class RegisteredCall:
    binding: StreamBinding
    on_stream: StreamHandler
    on_status: StatusHandler | None = None


class CallRegistry:
    """The calls this process has placed and not yet finished, keyed by their
    one-time stream token (unique per call by construction)."""

    def __init__(self) -> None:
        self._calls: dict[str, RegisteredCall] = {}

    def register(
        self,
        binding: StreamBinding,
        on_stream: StreamHandler,
        on_status: StatusHandler | None = None,
    ) -> None:
        self._calls[binding.token] = RegisteredCall(binding, on_stream, on_status)

    def remove(self, binding: StreamBinding) -> None:
        self._calls.pop(binding.token, None)

    def by_call_sid(self, call_sid: str | None) -> RegisteredCall | None:
        if call_sid is None:
            return None
        for registered in self._calls.values():
            if registered.binding.call_sid == call_sid:
                return registered
        return None

    def by_token(self, token: object) -> RegisteredCall | None:
        if not isinstance(token, str):
            return None
        # Compare every candidate in constant time rather than a dict lookup
        # keyed on the attacker-supplied value.
        found: RegisteredCall | None = None
        for registered in self._calls.values():
            if hmac.compare_digest(token, registered.binding.token):
                found = registered
        return found


def answer_url_for(public_base_url: str) -> str:
    return public_base_url.rstrip("/") + ANSWER_PATH


def status_url_for(public_base_url: str) -> str:
    return public_base_url.rstrip("/") + STATUS_PATH


def stream_url_for(public_base_url: str) -> str:
    return f"wss://{urlsplit(public_base_url).netloc}{STREAM_PATH}"


def build_answer_twiml(stream_url: str, token: str) -> str:
    response = ElementTree.Element("Response")
    connect = ElementTree.SubElement(response, "Connect")
    stream = ElementTree.SubElement(connect, "Stream", url=stream_url)
    ElementTree.SubElement(stream, "Parameter", name=TOKEN_PARAMETER, value=token)
    return '<?xml version="1.0" encoding="UTF-8"?>' + ElementTree.tostring(
        response, encoding="unicode"
    )


def create_app(
    *,
    auth_token: str,
    public_base_url: str,
    binding: StreamBinding,
    on_stream: StreamHandler,
    on_status: StatusHandler | None = None,
) -> FastAPI:
    registry = CallRegistry()
    registry.register(binding, on_stream, on_status)
    return create_registry_app(
        auth_token=auth_token, public_base_url=public_base_url, registry=registry
    )


def create_registry_app(
    *,
    auth_token: str,
    public_base_url: str,
    registry: CallRegistry,
) -> FastAPI:
    if not public_base_url.startswith("https://"):
        raise ValueError("public_base_url must be https (the ngrok https URL)")
    answer_url = answer_url_for(public_base_url)
    status_url = status_url_for(public_base_url)
    stream_url = stream_url_for(public_base_url)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        # Lets start-demo confirm the tunnel actually reaches this process.
        return {"status": "ok"}

    @app.post(ANSWER_PATH)
    async def answer(request: Request) -> Response:
        params = dict(parse_qsl((await request.body()).decode(), keep_blank_values=True))
        signature = request.headers.get("X-Twilio-Signature")
        if not is_valid_twilio_signature(auth_token, answer_url, params, signature):
            return Response(status_code=403)
        registered = registry.by_call_sid(params.get("CallSid"))
        if registered is None:
            return Response(status_code=403)
        return Response(
            content=build_answer_twiml(stream_url, registered.binding.token),
            media_type="application/xml",
        )

    @app.post(STATUS_PATH)
    async def status(request: Request) -> Response:
        params = dict(parse_qsl((await request.body()).decode(), keep_blank_values=True))
        signature = request.headers.get("X-Twilio-Signature")
        if not is_valid_twilio_signature(auth_token, status_url, params, signature):
            return Response(status_code=403)
        registered = registry.by_call_sid(params.get("CallSid"))
        # A call already finished and removed is not an error: Twilio is just late.
        if registered is not None and registered.on_status is not None:
            await registered.on_status(params.get("CallStatus", ""))
        return Response(status_code=204)

    @app.websocket(STREAM_PATH)
    async def stream(websocket: WebSocket) -> None:
        await websocket.accept()
        try:
            transport_type, call_data = await parse_telephony_websocket(websocket)
        except ValueError:
            return  # closed before sending anything — nothing to run
        registered = registry.by_token(call_data.body.get(TOKEN_PARAMETER))
        accepted = (
            transport_type == "twilio"
            and registered is not None
            and not registered.binding.claimed
            and registered.binding.call_sid is not None
            and call_data.call_id == registered.binding.call_sid
            and bool(call_data.stream_id)
        )
        if not accepted or registered is None:
            await websocket.close(code=_WS_POLICY_VIOLATION)
            return
        registered.binding.claimed = True
        assert call_data.stream_id is not None and call_data.call_id is not None
        try:
            await registered.on_stream(websocket, call_data.stream_id, call_data.call_id)
        finally:
            # Pipecat's transport normally closes the socket when the pipeline
            # ends; if the handler failed before that, don't leave Twilio's
            # stream (and the phone line) hanging open.
            if websocket.application_state is WebSocketState.CONNECTED:
                await websocket.close()

    return app
