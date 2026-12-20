from __future__ import annotations

from care_api.db.enums import CallDisposition
from scheduler.contact_facts import count_consecutive_failures


def test_no_history_is_zero() -> None:
    assert count_consecutive_failures([]) == 0


def test_counts_leading_failures_only() -> None:
    dispositions = [
        CallDisposition.NO_ANSWER,
        CallDisposition.BUSY,
        CallDisposition.UNREACHABLE,
        CallDisposition.COMPLETED,  # streak breaks here — everything after is ignored
        CallDisposition.NO_ANSWER,
    ]
    assert count_consecutive_failures(dispositions) == 3


def test_a_successful_most_recent_call_resets_the_streak_to_zero() -> None:
    dispositions = [CallDisposition.COMPLETED, CallDisposition.NO_ANSWER, CallDisposition.BUSY]
    assert count_consecutive_failures(dispositions) == 0


def test_wrong_person_and_declined_do_not_count_as_reachability_failures() -> None:
    dispositions = [CallDisposition.WRONG_PERSON, CallDisposition.NO_ANSWER]
    assert count_consecutive_failures(dispositions) == 0
