from __future__ import annotations

from notifier.channels import (
    DEFAULT_CHANNELS,
    DeliveryReceipt,
    StubDashboardChannel,
    StubSmsChannel,
)


def test_stub_sms_channel_reports_delivered() -> None:
    receipt = StubSmsChannel().send(to="+919812345678", body="hello")
    assert receipt == DeliveryReceipt(delivered=True)


def test_stub_dashboard_channel_reports_delivered() -> None:
    receipt = StubDashboardChannel().send(to="user-id", body="hello")
    assert receipt == DeliveryReceipt(delivered=True)


def test_default_channels_cover_sms_and_dashboard() -> None:
    assert set(DEFAULT_CHANNELS) == {"sms", "dashboard"}
