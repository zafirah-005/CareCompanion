"""The dev-only Twilio webhook + media-stream endpoints, exercised through
FastAPI's TestClient — no network, no real Twilio. The security properties
under test: an unsigned/mis-signed answer is refused, a stream without the
one-time token (or for a different call, or a second time) is refused.
"""

from __future__ import annotations

import json
from urllib.parse import urlencode
from xml.etree import ElementTree

import pytest
from fastapi import WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from providers.carrier.twilio import compute_twilio_signature
from voice_runner.twilio_server import (
    ANSWER_PATH,
    STREAM_PATH,
    CallRegistry,
    StreamBinding,
    answer_url_for,
    build_answer_twiml,
    create_app,
    create_registry_app,
    stream_url_for,
)

_TOKEN = "test_auth_token"
_PUBLIC = "https://abcd.ngrok-free.app"
_CALL_SID = "CA123"
_STREAM_TOKEN = "one-time-stream-token"


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, websocket: WebSocket, stream_sid: str, call_sid: str) -> None:
        del websocket
        self.calls.append((stream_sid, call_sid))


def _client(
    binding: StreamBinding | None = None, recorder: _Recorder | None = None
) -> tuple[TestClient, StreamBinding, _Recorder]:
    binding = binding or StreamBinding(token=_STREAM_TOKEN, call_sid=_CALL_SID)
    recorder = recorder or _Recorder()
    app = create_app(
        auth_token=_TOKEN, public_base_url=_PUBLIC, binding=binding, on_stream=recorder
    )
    return TestClient(app), binding, recorder


def _post_answer(client: TestClient, params: dict[str, str], *, signature: str | None) -> object:
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if signature is not None:
        headers["X-Twilio-Signature"] = signature
    return client.post(ANSWER_PATH, content=urlencode(params), headers=headers)


def _signed(params: dict[str, str]) -> str:
    return compute_twilio_signature(_TOKEN, answer_url_for(_PUBLIC), params)


def test_answer_returns_stream_twiml_with_the_one_time_token() -> None:
    client, _, _ = _client()
    params = {"CallSid": _CALL_SID, "From": "+15005550006", "To": "+919800000001"}

    response = _post_answer(client, params, signature=_signed(params))

    assert response.status_code == 200  # type: ignore[attr-defined]
    assert response.headers["content-type"].startswith("application/xml")  # type: ignore[attr-defined]
    root = ElementTree.fromstring(response.text)  # type: ignore[attr-defined]
    stream = root.find("./Connect/Stream")
    assert stream is not None
    assert stream.get("url") == "wss://abcd.ngrok-free.app/carrier/twilio/stream"
    parameter = stream.find("./Parameter")
    assert parameter is not None
    assert parameter.attrib == {"name": "token", "value": _STREAM_TOKEN}


@pytest.mark.parametrize("signature", [None, "", "bm90LWEtc2lnbmF0dXJl"])
def test_answer_refuses_a_missing_or_wrong_signature(signature: str | None) -> None:
    client, _, _ = _client()
    response = _post_answer(client, {"CallSid": _CALL_SID}, signature=signature)
    assert response.status_code == 403  # type: ignore[attr-defined]
    assert _STREAM_TOKEN not in response.text  # type: ignore[attr-defined]


def test_answer_refuses_a_validly_signed_request_for_another_call() -> None:
    client, _, _ = _client()
    params = {"CallSid": "CA_SOMEONE_ELSE"}
    response = _post_answer(client, params, signature=_signed(params))
    assert response.status_code == 403  # type: ignore[attr-defined]


def test_answer_refuses_before_the_carrier_has_returned_a_call_sid() -> None:
    client, _, _ = _client(StreamBinding(token=_STREAM_TOKEN))
    params = {"CallSid": _CALL_SID}
    response = _post_answer(client, params, signature=_signed(params))
    assert response.status_code == 403  # type: ignore[attr-defined]


def test_create_app_requires_an_https_public_url() -> None:
    with pytest.raises(ValueError, match="https"):
        create_app(
            auth_token=_TOKEN,
            public_base_url="http://abcd.ngrok-free.app",
            binding=StreamBinding(token=_STREAM_TOKEN),
            on_stream=_Recorder(),
        )


def test_url_helpers() -> None:
    assert answer_url_for("https://x.example/") == "https://x.example/carrier/twilio/answer"
    assert stream_url_for("https://x.example/") == "wss://x.example/carrier/twilio/stream"


def test_twiml_escapes_its_attributes() -> None:
    twiml = build_answer_twiml('wss://x.example/s?a=1&b="2"', "<tok>")
    root = ElementTree.fromstring(twiml)  # parses, so it was escaped correctly
    stream = root.find("./Connect/Stream")
    assert stream is not None
    assert stream.get("url") == 'wss://x.example/s?a=1&b="2"'
    parameter = stream.find("./Parameter")
    assert parameter is not None
    assert parameter.get("value") == "<tok>"


def _twilio_start(
    *, token: str | None = _STREAM_TOKEN, call_sid: str = _CALL_SID, stream_sid: str = "MZ1"
) -> list[str]:
    custom = {} if token is None else {"token": token}
    return [
        json.dumps({"event": "connected", "protocol": "Call", "version": "1.0.0"}),
        json.dumps(
            {
                "event": "start",
                "sequenceNumber": "1",
                "streamSid": stream_sid,
                "start": {
                    "streamSid": stream_sid,
                    "callSid": call_sid,
                    "customParameters": custom,
                },
            }
        ),
    ]


def _open_stream(client: TestClient, messages: list[str]) -> None:
    with client.websocket_connect(STREAM_PATH) as ws:
        for message in messages:
            ws.send_text(message)
        ws.receive_text()  # the server closes; this raises WebSocketDisconnect


def test_stream_hands_a_valid_twilio_stream_to_the_pipeline() -> None:
    client, binding, recorder = _client()

    with pytest.raises(WebSocketDisconnect):
        _open_stream(client, _twilio_start())

    assert recorder.calls == [("MZ1", _CALL_SID)]
    assert binding.claimed


def test_stream_leaves_an_already_closed_socket_alone() -> None:
    """The real pipeline's transport closes the socket itself when the call ends."""

    class _ClosingRecorder(_Recorder):
        async def __call__(self, websocket: WebSocket, stream_sid: str, call_sid: str) -> None:
            await super().__call__(websocket, stream_sid, call_sid)
            await websocket.close(code=1000)

    client, _, recorder = _client(recorder=_ClosingRecorder())

    with pytest.raises(WebSocketDisconnect) as excinfo:
        _open_stream(client, _twilio_start())

    assert excinfo.value.code == 1000
    assert len(recorder.calls) == 1


def test_stream_closes_the_socket_when_the_pipeline_handler_fails() -> None:
    class _FailingRecorder(_Recorder):
        async def __call__(self, websocket: WebSocket, stream_sid: str, call_sid: str) -> None:
            await super().__call__(websocket, stream_sid, call_sid)
            raise RuntimeError("pipeline blew up")

    client, _, _ = _client(recorder=_FailingRecorder())

    with (
        pytest.raises(RuntimeError, match="pipeline blew up"),
        client.websocket_connect(STREAM_PATH) as ws,
    ):
        for message in _twilio_start():
            ws.send_text(message)
        ws.receive_text()


@pytest.mark.parametrize(
    "messages",
    [
        _twilio_start(token="wrong-token"),
        _twilio_start(token=None),
        _twilio_start(call_sid="CA_SOMEONE_ELSE"),
        _twilio_start(stream_sid=""),
        [json.dumps({"event": "connected"}), json.dumps({"event": "media"})],
    ],
    ids=["wrong-token", "no-token", "other-call", "no-stream-sid", "not-twilio"],
)
def test_stream_refuses_an_unauthorised_stream(messages: list[str]) -> None:
    client, binding, recorder = _client()

    with pytest.raises(WebSocketDisconnect) as excinfo:
        _open_stream(client, messages)

    assert excinfo.value.code == 1008
    assert recorder.calls == []
    assert not binding.claimed


def test_stream_refuses_before_the_carrier_has_returned_a_call_sid() -> None:
    client, _, recorder = _client(StreamBinding(token=_STREAM_TOKEN))

    with pytest.raises(WebSocketDisconnect):
        _open_stream(client, _twilio_start())

    assert recorder.calls == []


def test_the_stream_token_is_single_use() -> None:
    client, _, recorder = _client()

    with pytest.raises(WebSocketDisconnect):
        _open_stream(client, _twilio_start())
    with pytest.raises(WebSocketDisconnect) as excinfo:
        _open_stream(client, _twilio_start())

    assert excinfo.value.code == 1008
    assert len(recorder.calls) == 1


def test_stream_closed_before_any_message_runs_nothing() -> None:
    client, _, recorder = _client()

    with client.websocket_connect(STREAM_PATH) as ws:
        ws.close()

    assert recorder.calls == []


# --------------------------------------------------------------------------- #
# CallRegistry: several concurrent calls through the same two endpoints
# --------------------------------------------------------------------------- #


def _registry_client(
    *calls: tuple[StreamBinding, _Recorder],
) -> TestClient:
    registry = CallRegistry()
    for binding, recorder in calls:
        registry.register(binding, recorder)
    return TestClient(
        create_registry_app(auth_token=_TOKEN, public_base_url=_PUBLIC, registry=registry)
    )


def test_each_concurrent_call_gets_its_own_token_and_only_its_own() -> None:
    first = (StreamBinding(token="token-one", call_sid="CA1"), _Recorder())
    second = (StreamBinding(token="token-two", call_sid="CA2"), _Recorder())
    client = _registry_client(first, second)

    tokens = {}
    for sid in ("CA1", "CA2"):
        params = {"CallSid": sid}
        response = _post_answer(client, params, signature=_signed(params))
        stream = ElementTree.fromstring(response.text).find("./Connect/Stream/Parameter")  # type: ignore[attr-defined]
        assert stream is not None
        tokens[sid] = stream.get("value")

    assert tokens == {"CA1": "token-one", "CA2": "token-two"}


def test_a_stream_is_handed_to_the_call_its_token_belongs_to() -> None:
    first = (StreamBinding(token="token-one", call_sid="CA1"), _Recorder())
    second = (StreamBinding(token="token-two", call_sid="CA2"), _Recorder())
    client = _registry_client(first, second)

    with pytest.raises(WebSocketDisconnect):
        _open_stream(client, _twilio_start(token="token-two", call_sid="CA2"))

    assert first[1].calls == []
    assert [call_sid for _, call_sid in second[1].calls] == ["CA2"]


def test_a_stream_cannot_use_another_calls_token() -> None:
    first = (StreamBinding(token="token-one", call_sid="CA1"), _Recorder())
    second = (StreamBinding(token="token-two", call_sid="CA2"), _Recorder())
    client = _registry_client(first, second)

    with pytest.raises(WebSocketDisconnect) as excinfo:
        _open_stream(client, _twilio_start(token="token-one", call_sid="CA2"))

    assert excinfo.value.code == 1008
    assert first[1].calls == [] and second[1].calls == []


def test_a_finished_call_is_removed_and_answers_nothing_more() -> None:
    binding = StreamBinding(token="token-one", call_sid="CA1")
    registry = CallRegistry()
    registry.register(binding, _Recorder())
    client = TestClient(
        create_registry_app(auth_token=_TOKEN, public_base_url=_PUBLIC, registry=registry)
    )
    registry.remove(binding)

    params = {"CallSid": "CA1"}
    assert _post_answer(client, params, signature=_signed(params)).status_code == 403  # type: ignore[attr-defined]


def test_registry_lookups_tolerate_missing_and_non_string_values() -> None:
    registry = CallRegistry()

    assert registry.by_call_sid(None) is None
    assert registry.by_token(None) is None
    assert registry.by_token(123) is None


def test_the_public_app_answers_a_health_check_for_the_tunnel() -> None:
    client = _registry_client()

    assert client.get("/healthz").json() == {"status": "ok"}


# --------------------------------------------------------------------------- #
# The call-ended status callback
# --------------------------------------------------------------------------- #

from voice_runner.twilio_server import STATUS_PATH, status_url_for  # noqa: E402


def _post_status(client: TestClient, params: dict[str, str], *, signed: bool = True) -> object:
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if signed:
        headers["X-Twilio-Signature"] = compute_twilio_signature(
            _TOKEN, status_url_for(_PUBLIC), params
        )
    return client.post(STATUS_PATH, content=urlencode(params), headers=headers)


def _status_client(seen: list[str]) -> TestClient:
    async def on_status(call_status: str) -> None:
        seen.append(call_status)

    app = create_app(
        auth_token=_TOKEN,
        public_base_url=_PUBLIC,
        binding=StreamBinding(token=_STREAM_TOKEN, call_sid=_CALL_SID),
        on_stream=_Recorder(),
        on_status=on_status,
    )
    return TestClient(app)


def test_status_callback_tells_the_call_its_line_has_ended() -> None:
    seen: list[str] = []
    response = _post_status(_status_client(seen), {"CallSid": _CALL_SID, "CallStatus": "completed"})
    assert response.status_code == 204  # type: ignore[attr-defined]
    assert seen == ["completed"]


def test_status_callback_with_a_bad_signature_is_refused() -> None:
    seen: list[str] = []
    response = _post_status(
        _status_client(seen), {"CallSid": _CALL_SID, "CallStatus": "completed"}, signed=False
    )
    assert response.status_code == 403  # type: ignore[attr-defined]
    assert seen == []


def test_status_callback_for_an_unknown_or_finished_call_is_ignored() -> None:
    seen: list[str] = []
    response = _post_status(_status_client(seen), {"CallSid": "CAother", "CallStatus": "completed"})
    assert response.status_code == 204  # type: ignore[attr-defined]
    assert seen == []
