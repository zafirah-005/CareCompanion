"""No carrier is wired up. Plivo/Exotel land here in the live-call phase."""

from __future__ import annotations


class StubCarrierProvider:
    name = "stub"

    def place_call(self, to_number: str, *, on_answer_webhook_url: str) -> str:
        del to_number, on_answer_webhook_url
        raise NotImplementedError(
            "No CarrierProvider is wired up. Plug in a Plivo/Exotel implementation "
            "for a live-call phase."
        )
