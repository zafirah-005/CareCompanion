"""CallPlacer — the boundary between the scheduling workflow and the live
call itself.

No carrier account exists yet (``providers.carrier`` is a stub) and there is
no webhook pipeline for voice-runner to report a disposition back through, so
placing a call and learning its outcome cannot be a real round trip today.
Same posture as ``notifier.channels.DeliveryChannel``: kept as an interface
so a real implementation (place the call via ``providers.carrier`` /
Plivo-Exotel, then await voice-runner's reported disposition) plugs in later
without touching the workflow or activity code that calls it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from care_api.db.enums import CallDisposition, LanguageCode


@dataclass(frozen=True)
class CallOutcome:
    carrier_call_id: str | None
    disposition: CallDisposition
    answered_by_patient: bool | None
    language_used: LanguageCode | None


class CallPlacer(Protocol):
    name: str

    def place_call(self, *, to_number: str, purpose: str, language: LanguageCode) -> CallOutcome:
        """Place one outbound call attempt and return its outcome. Never
        raises for an ordinary reachability failure — that's a
        ``CallOutcome`` with a retryable disposition, not an exception."""
        ...  # pragma: no cover - Protocol stub body, never executed


class StubCallPlacer:
    """No carrier or voice-runner pipeline is wired up yet. Reports every
    call ``unreachable`` — a conservative, honest stub outcome (never a
    fabricated success) so the attempt -> retry -> escalate lifecycle is
    exercisable end-to-end before a real carrier lands."""

    name = "stub"

    def place_call(self, *, to_number: str, purpose: str, language: LanguageCode) -> CallOutcome:
        del to_number, purpose
        return CallOutcome(
            carrier_call_id=None,
            disposition=CallDisposition.UNREACHABLE,
            answered_by_patient=None,
            language_used=language,
        )
