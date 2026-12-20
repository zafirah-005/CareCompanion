"""Turning call-attempt history into the ``contact.consecutive_failures``
fact ``rules_engine`` evaluates against. Pure — given the dispositions, no
database, no clock.
"""

from __future__ import annotations

from collections.abc import Sequence

from care_api.db.enums import CallDisposition

#: A "failure" for this fact's purpose — reachability failures only. A call
#: skipped for consent/DND/deferral reasons never counted as an attempt to
#: reach the patient, so it neither breaks nor extends the streak; it's
#: excluded before this function ever sees it (see ``count_consecutive_failures``).
_FAILURE = frozenset(
    {
        CallDisposition.NO_ANSWER,
        CallDisposition.BUSY,
        CallDisposition.UNREACHABLE,
        CallDisposition.DISCONNECTED,
    }
)


def count_consecutive_failures(dispositions_most_recent_first: Sequence[CallDisposition]) -> int:
    count = 0
    for disposition in dispositions_most_recent_first:
        if disposition not in _FAILURE:
            break
        count += 1
    return count
