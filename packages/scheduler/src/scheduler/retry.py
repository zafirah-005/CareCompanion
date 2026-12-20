"""What to do after one call attempt completes: retry, stop cleanly, or
escalate. Pure, like ``gating.check_gate`` — the disposition, attempt count
and window are passed in, nothing is read from the clock here.
"""

from __future__ import annotations

import datetime
import enum
from dataclasses import dataclass

from care_api.db.enums import CallDisposition
from scheduler.call_config import RetryPolicy

#: Dispositions worth retrying — the call didn't go through, but nothing
#: about the outcome rules out reaching the patient later today.
_RETRYABLE = frozenset(
    {
        CallDisposition.NO_ANSWER,
        CallDisposition.BUSY,
        CallDisposition.UNREACHABLE,
        CallDisposition.DISCONNECTED,
    }
)

#: The call connected and the conversation ran (fully or partially) — nothing
#: left to retry or escalate about *reachability*.
_SUCCESSFUL = frozenset({CallDisposition.COMPLETED, CallDisposition.PARTIAL})

#: The patient (or whoever answered) was reached and gave a clear answer that
#: retrying won't change — surfaced to the care team once, not retried.
_TERMINAL_NEEDS_REVIEW = frozenset({CallDisposition.WRONG_PERSON, CallDisposition.DECLINED})


class AttemptAction(enum.StrEnum):
    RETRY = "retry"
    DONE = "done"
    ESCALATE = "escalate"


@dataclass(frozen=True)
class AttemptDecision:
    action: AttemptAction
    retry_at: datetime.datetime | None = None


def decide_next_attempt(
    *,
    disposition: CallDisposition,
    attempt_number: int,
    now: datetime.datetime,
    window_end: datetime.datetime,
    retry: RetryPolicy,
) -> AttemptDecision:
    if disposition in _SUCCESSFUL:
        return AttemptDecision(AttemptAction.DONE)

    if disposition in _TERMINAL_NEEDS_REVIEW:
        return AttemptDecision(AttemptAction.ESCALATE)

    assert disposition in _RETRYABLE, f"unhandled disposition for retry decision: {disposition!r}"

    if attempt_number >= retry.max_attempts:
        return AttemptDecision(AttemptAction.ESCALATE)

    retry_at = now + retry.retry_delay
    if retry_at >= window_end:
        return AttemptDecision(AttemptAction.ESCALATE)
    return AttemptDecision(AttemptAction.RETRY, retry_at)
