"""Sarvam TTS client, exercised against a mocked HTTP transport — never the
real network, never the real API key.
"""

from __future__ import annotations

import base64
import json

import httpx
import pytest

from providers.tts.base import TTSProviderError
from providers.tts.sarvam import SarvamTTSProvider


def _client_returning(handler: httpx.MockTransport) -> httpx.Client:
    return httpx.Client(transport=handler)


def _audio_response(audio_bytes: bytes = b"RIFF....WAVEfake", request_id: str = "req-1") -> dict:
    return {"request_id": request_id, "audios": [base64.b64encode(audio_bytes).decode("ascii")]}


def test_synthesize_sends_the_documented_request_shape() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["headers"] = dict(request.headers)
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.read())
        return httpx.Response(200, json=_audio_response())

    provider = SarvamTTSProvider(
        "sk_test_key", client=_client_returning(httpx.MockTransport(handler))
    )

    result = provider.synthesize("Hello, this is a check-in call.", language="mr", voice="anushka")

    assert result.audio == b"RIFF....WAVEfake"
    assert result.request_id == "req-1"
    assert result.latency_ms >= 0
    assert captured["url"] == "https://api.sarvam.ai/text-to-speech"
    assert captured["headers"]["api-subscription-key"] == "sk_test_key"
    body = captured["body"]
    assert body["text"] == "Hello, this is a check-in call."
    assert body["language_code"] == "mr-IN"
    assert body["speaker"] == "anushka"
    assert body["model"] == "bulbul:v3"
    # Never send the key any other way (e.g. in the body).
    assert "sk_test_key" not in json.dumps(body)


def test_synthesize_decodes_the_base64_audio() -> None:
    raw_audio = b"\x00\x01\x02real-ish-wav-bytes"
    handler = httpx.MockTransport(
        lambda request: httpx.Response(200, json=_audio_response(raw_audio))
    )
    provider = SarvamTTSProvider("k", client=_client_returning(handler))

    result = provider.synthesize("text", language="en", voice="anushka")

    assert result.audio == raw_audio


def test_synthesize_rejects_an_unsupported_language() -> None:
    provider = SarvamTTSProvider(
        "k", client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    )
    with pytest.raises(ValueError, match="unsupported language"):
        provider.synthesize("text", language="fr", voice="anushka")


def test_synthesize_raises_on_a_non_200_response() -> None:
    handler = httpx.MockTransport(lambda request: httpx.Response(401, json={"error": "bad key"}))
    provider = SarvamTTSProvider("bad-key", client=_client_returning(handler))

    with pytest.raises(TTSProviderError, match="HTTP 401"):
        provider.synthesize("text", language="hi", voice="anushka")


def test_synthesize_raises_when_the_response_has_no_audio() -> None:
    handler = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"request_id": "req-1", "audios": []})
    )
    provider = SarvamTTSProvider("k", client=_client_returning(handler))

    with pytest.raises(TTSProviderError, match="no audio"):
        provider.synthesize("text", language="en", voice="anushka")


def test_synthesize_wraps_a_network_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    provider = SarvamTTSProvider("k", client=_client_returning(httpx.MockTransport(handler)))

    with pytest.raises(TTSProviderError, match="Sarvam request failed"):
        provider.synthesize("text", language="en", voice="anushka")


def test_empty_api_key_is_rejected_at_construction() -> None:
    with pytest.raises(ValueError, match="non-empty"):
        SarvamTTSProvider("")


def test_close_closes_the_underlying_http_client() -> None:
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    provider = SarvamTTSProvider("k", client=client)

    provider.close()

    assert client.is_closed
