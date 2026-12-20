"""Twilio outbound calls — **dev-only**, never for a real patient.

Twilio has no India region: a call's media stream and call records transit
Twilio's US infrastructure. CLAUDE.md requires patient data to stay in India,
and docs/architecture.md names Plivo/Exotel as the production carriers. So this
provider exists only to let a developer ring their *own* verified phone with a
``--demo`` patient, and it enforces that in code rather than in a README:

- it refuses to construct outside ``environment == "development"``;
- it refuses to dial any number not on an explicit allowlist
  (``TWILIO_ALLOWED_TO_NUMBERS``) — an empty allowlist dials nothing;
- it asks Twilio not to record the call.

Contract (twilio.com/docs/voice/api/call-resource, checked 2026-09-28): POST
``/2010-04-01/Accounts/{AccountSid}/Calls.json``, form-encoded ``To`` /
``From`` / ``Url``, HTTP basic auth ``AccountSid:AuthToken``; 201 with the new
call's ``sid``. Twilio then POSTs to ``Url`` when the call is answered, signing
the request with ``X-Twilio-Signature`` (twilio.com/docs/usage/security) —
:func:`is_valid_twilio_signature` checks that.

Plain ``httpx`` rather than the ``twilio`` SDK, same as the Sarvam providers:
one endpoint and one HMAC don't justify a dependency.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from collections.abc import Iterable, Mapping

import httpx

from providers.carrier.base import CarrierProviderError

TWILIO_API_BASE = "https://api.twilio.com"

#: The only environment this provider will run in (care_api.config's default).
DEV_ENVIRONMENT = "development"

_E164 = re.compile(r"^\+[1-9]\d{6,14}$")


class TwilioDevOnlyError(CarrierProviderError):
    """Refused by the dev-only guard: wrong environment or number not allowlisted."""


def parse_allowed_numbers(raw: str | None) -> frozenset[str]:
    """``TWILIO_ALLOWED_TO_NUMBERS`` is a comma-separated list of E.164 numbers.
    A malformed entry fails loudly rather than being silently dropped — a typo
    must not look like "allowlist is fine, the call just didn't go through"."""
    if not raw:
        return frozenset()
    numbers = frozenset(part.strip() for part in raw.split(",") if part.strip())
    for number in numbers:
        _require_e164(number, what="allowlisted number")
    return numbers


def _require_e164(number: str, *, what: str) -> None:
    if not _E164.match(number):
        raise ValueError(f"{what} must be E.164 (e.g. +919812345678), got {number!r}")


def compute_twilio_signature(auth_token: str, url: str, params: Mapping[str, str]) -> str:
    """Twilio's request signature: base64(HMAC-SHA1(auth_token, url + each
    POST param's name+value, sorted by name))."""
    payload = url + "".join(f"{key}{params[key]}" for key in sorted(params))
    digest = hmac.new(auth_token.encode(), payload.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def is_valid_twilio_signature(
    auth_token: str, url: str, params: Mapping[str, str], signature: str | None
) -> bool:
    """``url`` must be the public URL Twilio called (the ngrok one), not the
    local URL the request arrived on behind the tunnel."""
    if not signature:
        return False
    expected = compute_twilio_signature(auth_token, url, params)
    return hmac.compare_digest(expected, signature)


class TwilioCarrierProvider:
    name = "twilio"

    def __init__(
        self,
        account_sid: str,
        auth_token: str,
        from_number: str,
        *,
        environment: str,
        allowed_to_numbers: Iterable[str],
        base_url: str = TWILIO_API_BASE,
        client: httpx.Client | None = None,
        timeout_s: float = 15.0,
    ) -> None:
        if environment != DEV_ENVIRONMENT:
            raise TwilioDevOnlyError(
                f"TwilioCarrierProvider is dev-only (Twilio has no India region); "
                f"refusing to run in environment={environment!r}"
            )
        if not account_sid or not auth_token or not from_number:
            raise ValueError(
                "TwilioCarrierProvider requires account_sid, auth_token and from_number"
            )
        _require_e164(from_number, what="from_number")
        self._account_sid = account_sid
        self._auth_token = auth_token
        self._from_number = from_number
        self._allowed_to_numbers = frozenset(allowed_to_numbers)
        self._base_url = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=timeout_s)

    def allows(self, to_number: str) -> bool:
        """Whether the dev-only guard would let :meth:`place_call` dial this number."""
        return to_number in self._allowed_to_numbers

    def place_call(
        self,
        to_number: str,
        *,
        on_answer_webhook_url: str,
        status_callback_url: str | None = None,
    ) -> str:
        if not self.allows(to_number):
            raise TwilioDevOnlyError(
                "refusing to dial a number that is not in TWILIO_ALLOWED_TO_NUMBERS"
            )
        if not on_answer_webhook_url.startswith("https://"):
            # The answer response carries the stream's one-time token.
            raise ValueError("on_answer_webhook_url must be https")
        if status_callback_url is not None and not status_callback_url.startswith("https://"):
            raise ValueError("status_callback_url must be https")

        form = {
            "To": to_number,
            "From": self._from_number,
            "Url": on_answer_webhook_url,
            "Method": "POST",
            "Record": "false",
        }
        if status_callback_url is not None:
            # "completed" is Twilio's terminal event: it fires however the call
            # ended (hang-up, busy, no-answer, failed, cancelled).
            form["StatusCallback"] = status_callback_url
            form["StatusCallbackMethod"] = "POST"
            form["StatusCallbackEvent"] = "completed"

        url = f"{self._base_url}/2010-04-01/Accounts/{self._account_sid}/Calls.json"
        try:
            response = self._client.post(
                url,
                auth=(self._account_sid, self._auth_token),
                data=form,
            )
        except httpx.HTTPError as exc:
            raise CarrierProviderError(f"Twilio request failed: {exc}") from exc

        if response.status_code != httpx.codes.CREATED:
            # Only Twilio's numeric error code, never the body — it can echo
            # the dialled number back.
            raise CarrierProviderError(
                f"Twilio returned HTTP {response.status_code} (code={_twilio_error_code(response)})"
            )
        try:
            call_sid = response.json()["sid"]
        except (ValueError, KeyError, TypeError) as exc:
            raise CarrierProviderError("Twilio response had no call sid") from exc
        if not isinstance(call_sid, str) or not call_sid:
            raise CarrierProviderError("Twilio response had no call sid")
        return call_sid

    def close(self) -> None:
        self._client.close()


def _twilio_error_code(response: httpx.Response) -> object:
    try:
        body = response.json()
    except ValueError:
        return None
    return body.get("code") if isinstance(body, dict) else None
