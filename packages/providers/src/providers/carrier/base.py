"""CarrierProvider — the interface every telephony carrier implements.

The only real implementation is ``providers.carrier.twilio``, and it is a
**dev-only** harness (Twilio has no India region, so it refuses to run outside
``development`` or to dial any number not on an explicit allowlist — see that
module's docstring). The production carriers named in docs/architecture.md,
Plivo and Exotel, are still not implemented; they plug in here without
touching voice-runner's pipeline code.
"""

from __future__ import annotations

from typing import Protocol


class CarrierProviderError(Exception):
    """A carrier request failed (network, HTTP error, bad response shape, ...)."""


class CarrierProvider(Protocol):
    name: str

    def place_call(self, to_number: str, *, on_answer_webhook_url: str) -> str:
        """Place an outbound call; return the carrier's call id."""
        ...  # pragma: no cover - Protocol stub body, never executed
