"""Delivery channels — kept as an interface only, same posture as
``providers.carrier.base.CarrierProvider``: no SMS/WhatsApp/voice-notify
account exists yet, so every concrete implementation here is a stub. A real
Twilio/Plivo/Exotel-backed channel plugs in later without touching
``dispatch.py``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class DeliveryReceipt:
    delivered: bool
    provider_message_id: str | None = None


class DeliveryChannel(Protocol):
    name: str

    def send(self, *, to: str, body: str) -> DeliveryReceipt:
        """Send ``body`` to ``to`` (a phone number, or an internal user id for
        an in-app channel). Never raises for an ordinary delivery failure —
        that is ``DeliveryReceipt(delivered=False)``, not an exception."""
        ...  # pragma: no cover - Protocol stub body, never executed


class StubSmsChannel:
    """No SMS account exists yet. Reports every send as delivered so the
    lifecycle (record -> escalate -> acknowledge) is exercisable end-to-end
    before a real provider is wired in."""

    name = "sms"

    def send(self, *, to: str, body: str) -> DeliveryReceipt:
        del to, body
        return DeliveryReceipt(delivered=True)


class StubDashboardChannel:
    """The care-team route: a notification the dashboard reads from
    ``notifications`` directly, no outbound send at all — "delivered" the
    instant the row exists."""

    name = "dashboard"

    def send(self, *, to: str, body: str) -> DeliveryReceipt:
        del to, body
        return DeliveryReceipt(delivered=True)


DEFAULT_CHANNELS: dict[str, DeliveryChannel] = {
    "sms": StubSmsChannel(),
    "dashboard": StubDashboardChannel(),
}
