from __future__ import annotations

import datetime

import pytest

from care_api.db.enums import CallDisposition
from scheduler.call_config import RetryPolicy
from scheduler.retry import AttemptAction, decide_next_attempt

_NOW = datetime.datetime(2026, 9, 10, 10, 0, tzinfo=datetime.UTC)
_WINDOW_END = _NOW + datetime.timedelta(hours=8)
_RETRY = RetryPolicy(max_attempts=3, retry_delay=datetime.timedelta(minutes=30))


@pytest.mark.parametrize("disposition", [CallDisposition.COMPLETED, CallDisposition.PARTIAL])
def test_reachable_dispositions_are_done(disposition: CallDisposition) -> None:
    decision = decide_next_attempt(
        disposition=disposition,
        attempt_number=1,
        now=_NOW,
        window_end=_WINDOW_END,
        retry=_RETRY,
    )
    assert decision.action is AttemptAction.DONE
    assert decision.retry_at is None


@pytest.mark.parametrize("disposition", [CallDisposition.WRONG_PERSON, CallDisposition.DECLINED])
def test_terminal_review_dispositions_escalate_without_retrying(
    disposition: CallDisposition,
) -> None:
    decision = decide_next_attempt(
        disposition=disposition,
        attempt_number=1,
        now=_NOW,
        window_end=_WINDOW_END,
        retry=_RETRY,
    )
    assert decision.action is AttemptAction.ESCALATE


@pytest.mark.parametrize(
    "disposition",
    [
        CallDisposition.NO_ANSWER,
        CallDisposition.BUSY,
        CallDisposition.UNREACHABLE,
        CallDisposition.DISCONNECTED,
    ],
)
def test_retryable_dispositions_retry_when_budget_and_window_allow(
    disposition: CallDisposition,
) -> None:
    decision = decide_next_attempt(
        disposition=disposition,
        attempt_number=1,
        now=_NOW,
        window_end=_WINDOW_END,
        retry=_RETRY,
    )
    assert decision.action is AttemptAction.RETRY
    assert decision.retry_at == _NOW + _RETRY.retry_delay


def test_escalates_once_max_attempts_is_reached() -> None:
    decision = decide_next_attempt(
        disposition=CallDisposition.NO_ANSWER,
        attempt_number=3,
        now=_NOW,
        window_end=_WINDOW_END,
        retry=_RETRY,
    )
    assert decision.action is AttemptAction.ESCALATE


def test_escalates_instead_of_retrying_past_the_call_window() -> None:
    almost_closed = _WINDOW_END - datetime.timedelta(minutes=10)
    decision = decide_next_attempt(
        disposition=CallDisposition.NO_ANSWER,
        attempt_number=1,
        now=almost_closed,
        window_end=_WINDOW_END,
        retry=_RETRY,
    )
    assert decision.action is AttemptAction.ESCALATE
