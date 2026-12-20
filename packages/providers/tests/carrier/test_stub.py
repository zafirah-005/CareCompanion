from __future__ import annotations

import pytest

from providers.carrier.stub import StubCarrierProvider


def test_place_call_is_not_implemented() -> None:
    provider = StubCarrierProvider()
    with pytest.raises(NotImplementedError, match="No CarrierProvider"):
        provider.place_call("+919812345678", on_answer_webhook_url="https://example.test/answer")
