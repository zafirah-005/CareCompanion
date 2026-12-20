"""Sarvam client, exercised against a mocked HTTP transport — never the real
network, never the real API key.
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from providers.asr.base import ASRProviderError
from providers.asr.sarvam import LANGUAGE_TO_SARVAM_CODE, SarvamASRProvider


def _client_returning(handler: httpx.MockTransport) -> httpx.Client:
    return httpx.Client(transport=handler)


def test_transcribe_sends_the_documented_request_shape(make_wav: Path) -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["headers"] = dict(request.headers)
        captured["url"] = str(request.url)
        captured["body"] = request.read()
        return httpx.Response(
            200, json={"transcript": "नमस्कार", "language_code": "mr-IN", "request_id": "req-1"}
        )

    provider = SarvamASRProvider(
        "sk_test_key", client=_client_returning(httpx.MockTransport(handler))
    )

    result = provider.transcribe(make_wav("a.wav"), language="mr")

    assert result.transcript == "नमस्कार"
    assert result.language_code == "mr-IN"
    assert result.request_id == "req-1"
    assert result.latency_ms >= 0
    assert captured["url"] == "https://api.sarvam.ai/speech-to-text"
    assert captured["headers"]["api-subscription-key"] == "sk_test_key"
    # Never send the key any other way (e.g. in the body/query string).
    assert b"sk_test_key" not in captured["body"]  # type: ignore[operator]
    assert b'name="language_code"' in captured["body"]  # type: ignore[operator]
    assert b"mr-IN" in captured["body"]  # type: ignore[operator]


def test_transcribe_rejects_an_unsupported_language(make_wav: Path) -> None:
    provider = SarvamASRProvider(
        "k", client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    )
    with pytest.raises(ValueError, match="unsupported language"):
        provider.transcribe(make_wav(), language="fr")


def test_transcribe_raises_on_a_non_200_response(make_wav: Path) -> None:
    handler = httpx.MockTransport(lambda request: httpx.Response(401, json={"error": "bad key"}))
    provider = SarvamASRProvider("bad-key", client=_client_returning(handler))

    with pytest.raises(ASRProviderError, match="HTTP 401"):
        provider.transcribe(make_wav(), language="hi")


def test_transcribe_wraps_a_network_error(make_wav: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    provider = SarvamASRProvider("k", client=_client_returning(httpx.MockTransport(handler)))

    with pytest.raises(ASRProviderError, match="Sarvam request failed"):
        provider.transcribe(make_wav(), language="en")


def test_empty_api_key_is_rejected_at_construction() -> None:
    with pytest.raises(ValueError, match="non-empty"):
        SarvamASRProvider("")


def test_all_product_languages_have_a_sarvam_code() -> None:
    assert set(LANGUAGE_TO_SARVAM_CODE) == {"mr", "hi", "en"}


def test_close_closes_the_underlying_http_client() -> None:
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    provider = SarvamASRProvider("k", client=client)

    provider.close()

    assert client.is_closed
