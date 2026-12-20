"""The preflight gate ``docs/architecture.md`` describes: "consent valid,
programme active, not in DND, attempts not exhausted. A failed gate is
recorded with a disposition, never silently skipped."

Pure decision, like ``notifier.escalation.decide_escalation`` — every input
the gate needs is passed in, nothing is read from the clock or the database
here. The one exception CLAUDE.md and the 3.3 brief both call out by name:
a "don't call now" deferral never suppresses a safety-critical contact — that
branch is `SAFETY_CRITICAL_OVERRIDE`, not a silent fall-through, so it is
easy to find and to test.
"""

from __future__ import annotations

import datetime
import enum
from dataclasses import dataclass

from care_api.db.enums import CallDisposition


class GateAction(enum.StrEnum):
    PROCEED = "proceed"  # nothing blocks placing the call now
    WAIT = "wait"  # blocked, but only for now — try again at `resume_at`
    STOP_FOR_TODAY = "stop_for_today"  # blocked for the rest of today's call window


class GateReason(enum.StrEnum):
    NO_CONSENT = "no_consent"
    DND = "dnd"
    DEFERRED = "deferred"
    SAFETY_CRITICAL_OVERRIDE = "safety_critical_override"


@dataclass(frozen=True)
class GateResult:
    action: GateAction
    reason: GateReason | None
    #: Set only when a blocked attempt still has to be recorded (CM-07: every
    #: attempt gets a disposition, including ones never placed).
    disposition: CallDisposition | None
    resume_at: datetime.datetime | None = None


def check_gate(
    *,
    now: datetime.datetime,
    window_end: datetime.datetime,
    voice_contact_consented: bool,
    data_processing_consented: bool,
    dnd_until: datetime.datetime | None,
    deferred_until: datetime.datetime | None,
    is_safety_critical: bool,
) -> GateResult:
    """``dnd_until``/``deferred_until`` are the instant each condition clears,
    or ``None`` if it doesn't currently apply. Consent is checked first — a
    withdrawn consent is a hard stop, never something to retry past.

    4.3: ``voice_contact`` and ``data_processing`` are both unconditionally
    required to place a call at all (``activation._ALWAYS_REQUIRED_PURPOSES``)
    — a call can't be placed without processing what the patient says, so
    withdrawing either one gates the same way, on the same disposition."""
    if not (voice_contact_consented and data_processing_consented):
        return GateResult(
            GateAction.STOP_FOR_TODAY, GateReason.NO_CONSENT, CallDisposition.SKIPPED_NO_CONSENT
        )

    if deferred_until is not None and now < deferred_until:
        if is_safety_critical:
            # The one exception: a deferral request never suppresses a
            # safety-critical contact. The call still isn't placed (the
            # patient's "not now" is honoured), but this is routed to the
            # care team for a decision rather than silently dropped or
            # silently retried as an ordinary deferral.
            return GateResult(
                GateAction.STOP_FOR_TODAY,
                GateReason.SAFETY_CRITICAL_OVERRIDE,
                CallDisposition.SKIPPED_DEFERRED,
            )
        resume_at = min(deferred_until, window_end)
        if resume_at >= window_end:
            return GateResult(
                GateAction.STOP_FOR_TODAY, GateReason.DEFERRED, CallDisposition.SKIPPED_DEFERRED
            )
        return GateResult(
            GateAction.WAIT, GateReason.DEFERRED, CallDisposition.SKIPPED_DEFERRED, resume_at
        )

    if dnd_until is not None and now < dnd_until:
        resume_at = min(dnd_until, window_end)
        if resume_at >= window_end:
            return GateResult(
                GateAction.STOP_FOR_TODAY, GateReason.DND, CallDisposition.SKIPPED_DND
            )
        return GateResult(GateAction.WAIT, GateReason.DND, CallDisposition.SKIPPED_DND, resume_at)

    return GateResult(GateAction.PROCEED, None, None)
