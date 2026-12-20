"""Twilio carrier, exercised against a mocked HTTP transport — never the real
network, never a real account. Includes the dev-only guard: Twilio has no
India region, so this provider must refuse anything but a developer's own
allowlisted number in ``development``.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from urllib.parse import parse_qs

import httpx
import pytest

from providers.carrier.base import CarrierProviderError
from providers.carrier.twilio import (
    TwilioCarrierProvider,
    TwilioDevOnlyError,
    compute_twilio_signature,
    is_valid_twilio_signature,
    parse_allowed_numbers,
)

_SID = "AC00000000000000000000000000000000"
_TOKEN = "test_auth_token"
_FROM = "+15005550006"
_TO = "+919800000001"
_ANSWER_URL = "https://example.ngrok-free.app/carrier/twilio/answer"


def _provider(
    handler: object = None,
    *,
    environment: str = "development",
    allowed: frozenset[str] = frozenset({_TO}),
) -> TwilioCarrierProvider:
    def default(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(201, json={"sid": "CA123"})

    transport = httpx.MockTransport(handler or default)  # type: ignore[arg-type]
    return TwilioCarrierProvider(
        _SID,
        _TOKEN,
        _FROM,
        environment=environment,
        allowed_to_numbers=allowed,
        client=httpx.Client(transport=transport),
    )


def test_place_call_sends_the_documented_request_shape() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers["authorization"]
        captured["form"] = parse_qs(request.read().decode())
        return httpx.Response(201, json={"sid": "CA123"})

    call_sid = _provider(handler).place_call(_TO, on_answer_webhook_url=_ANSWER_URL)

    assert call_sid == "CA123"
    assert captured["url"] == f"https://api.twilio.com/2010-04-01/Accounts/{_SID}/Calls.json"
    expected_auth = base64.b64encode(f"{_SID}:{_TOKEN}".encode()).decode()
    assert captured["auth"] == f"Basic {expected_auth}"
    assert captured["form"] == {
        "To": [_TO],
        "From": [_FROM],
        "Url": [_ANSWER_URL],
        "Method": ["POST"],
        # Dev-only harness: never ask Twilio to keep a recording outside India.
        "Record": ["false"],
    }


def test_the_auth_token_never_travels_in_the_request_body() -> None:
    captured: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.read()
        return httpx.Response(201, json={"sid": "CA123"})

    _provider(handler).place_call(_TO, on_answer_webhook_url=_ANSWER_URL)

    assert _TOKEN.encode() not in captured["body"]


def test_refuses_to_construct_outside_development() -> None:
    for environment in ("staging", "production", ""):
        with pytest.raises(TwilioDevOnlyError, match="dev-only"):
            _provider(environment=environment)


def test_refuses_to_dial_a_number_not_on_the_allowlist() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(201, json={"sid": "CA123"})

    with pytest.raises(TwilioDevOnlyError, match="TWILIO_ALLOWED_TO_NUMBERS"):
        _provider(handler).place_call("+919800000002", on_answer_webhook_url=_ANSWER_URL)
    assert calls == []  # refused before any request left the process


def test_allows_reports_the_allowlist() -> None:
    provider = _provider()
    assert provider.allows(_TO)
    assert not provider.allows("+919800000002")


def test_an_empty_allowlist_dials_nothing() -> None:
    with pytest.raises(TwilioDevOnlyError):
        _provider(allowed=frozenset()).place_call(_TO, on_answer_webhook_url=_ANSWER_URL)


def test_refuses_a_plain_http_answer_url() -> None:
    with pytest.raises(ValueError, match="https"):
        _provider().place_call(_TO, on_answer_webhook_url="http://example.com/answer")


@pytest.mark.parametrize(
    ("sid", "token", "from_number"),
    [("", _TOKEN, _FROM), (_SID, "", _FROM), (_SID, _TOKEN, "")],
)
def test_requires_credentials(sid: str, token: str, from_number: str) -> None:
    with pytest.raises(ValueError, match="requires"):
        TwilioCarrierProvider(
            sid, token, from_number, environment="development", allowed_to_numbers=()
        )


def test_requires_an_e164_from_number() -> None:
    with pytest.raises(ValueError, match=r"E.164"):
        TwilioCarrierProvider(
            _SID, _TOKEN, "9784103087", environment="development", allowed_to_numbers=()
        )


def test_a_network_failure_is_a_carrier_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(CarrierProviderError, match="request failed"):
        _provider(handler).place_call(_TO, on_answer_webhook_url=_ANSWER_URL)


def test_an_http_error_reports_twilios_code_but_not_the_body() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(
            400, json={"code": 21219, "message": f"The number {_TO} is unverified."}
        )

    with pytest.raises(CarrierProviderError) as excinfo:
        _provider(handler).place_call(_TO, on_answer_webhook_url=_ANSWER_URL)

    assert "HTTP 400" in str(excinfo.value)
    assert "21219" in str(excinfo.value)
    assert _TO not in str(excinfo.value)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, text="not json"),
        httpx.Response(500, json=["not", "a", "dict"]),
    ],
)
def test_an_http_error_without_a_json_object_body_still_raises(response: httpx.Response) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return response

    with pytest.raises(CarrierProviderError, match="code=None"):
        _provider(handler).place_call(_TO, on_answer_webhook_url=_ANSWER_URL)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(201, text="not json"),
        httpx.Response(201, json={}),
        httpx.Response(201, json=["sid"]),
        httpx.Response(201, json={"sid": ""}),
        httpx.Response(201, json={"sid": 42}),
    ],
)
def test_a_201_without_a_call_sid_is_a_carrier_error(response: httpx.Response) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return response

    with pytest.raises(CarrierProviderError, match="no call sid"):
        _provider(handler).place_call(_TO, on_answer_webhook_url=_ANSWER_URL)


def test_close_closes_the_http_client() -> None:
    provider = _provider()
    provider.close()
    assert provider._client.is_closed


def test_default_client_is_created_when_none_is_given() -> None:
    provider = TwilioCarrierProvider(
        _SID, _TOKEN, _FROM, environment="development", allowed_to_numbers=()
    )
    try:
        assert isinstance(provider._client, httpx.Client)
    finally:
        provider.close()


def test_parse_allowed_numbers() -> None:
    assert parse_allowed_numbers(None) == frozenset()
    assert parse_allowed_numbers("") == frozenset()
    assert parse_allowed_numbers(" +919800000001 , +919800000002,") == frozenset(
        {"+919800000001", "+919800000002"}
    )


def test_parse_allowed_numbers_rejects_a_malformed_entry() -> None:
    with pytest.raises(ValueError, match=r"E.164"):
        parse_allowed_numbers("+919800000001,98000 00002")


def test_signature_matches_twilios_documented_algorithm() -> None:
    """Independent re-derivation of twilio.com/docs/usage/security: the URL,
    then each POST param's name and value concatenated in name order,
    HMAC-SHA1'd with the auth token and base64'd."""
    params = {"To": _TO, "CallSid": "CA123", "From": _FROM}
    payload = _ANSWER_URL + "CallSidCA123" + f"From{_FROM}" + f"To{_TO}"
    expected = base64.b64encode(
        hmac.new(_TOKEN.encode(), payload.encode(), hashlib.sha1).digest()
    ).decode()

    assert compute_twilio_signature(_TOKEN, _ANSWER_URL, params) == expected


def test_is_valid_twilio_signature() -> None:
    params = {"CallSid": "CA123"}
    good = compute_twilio_signature(_TOKEN, _ANSWER_URL, params)

    assert is_valid_twilio_signature(_TOKEN, _ANSWER_URL, params, good)
    assert not is_valid_twilio_signature(_TOKEN, _ANSWER_URL, params, None)
    assert not is_valid_twilio_signature(_TOKEN, _ANSWER_URL, params, "")
    assert not is_valid_twilio_signature("other_token", _ANSWER_URL, params, good)
    assert not is_valid_twilio_signature(_TOKEN, _ANSWER_URL, {"CallSid": "CA999"}, good)
    # Signed for the public URL — the local URL behind the tunnel doesn't match.
    assert not is_valid_twilio_signature(
        _TOKEN, "http://127.0.0.1:8765/carrier/twilio/answer", params, good
    )


def test_place_call_asks_twilio_to_report_when_the_call_ends() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["form"] = parse_qs(request.read().decode())
        return httpx.Response(201, json={"sid": "CA123"})

    status_url = "https://example.ngrok-free.app/carrier/twilio/status"
    _provider(handler).place_call(
        _TO, on_answer_webhook_url=_ANSWER_URL, status_callback_url=status_url
    )

    form = captured["form"]
    assert isinstance(form, dict)
    assert form["StatusCallback"] == [status_url]
    assert form["StatusCallbackMethod"] == ["POST"]
    assert form["StatusCallbackEvent"] == ["completed"]


def test_refuses_a_plain_http_status_callback_url() -> None:
    with pytest.raises(ValueError, match="https"):
        _provider().place_call(
            _TO,
            on_answer_webhook_url=_ANSWER_URL,
            status_callback_url="http://example.com/status",
        )
