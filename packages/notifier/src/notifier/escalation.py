"""The escalation decision: pure, like ``rules_engine.evaluate`` — no I/O, no
clock read internally, ``now`` always passed in. Kept separate from
``dispatch.py`` (which does the actual querying/sending/writing) so the
"who gets notified next, and when" logic is independently testable and
replayable, the same reasoning CLAUDE.md gives for keeping rules-engine pure.
"""

from __future__ import annotations

import datetime
import enum
from collections.abc import Sequence
from dataclasses import dataclass

from care_api.db.enums import AlertState


class EscalationAction(enum.StrEnum):
    NOTIFY = "notify"  # send to pathway[stage_index] now
    WAIT = "wait"  # already notified this stage; SLA hasn't expired
    EXHAUSTED = "exhausted"  # every pathway contact has been tried; needs a human
    SETTLED = "settled"  # alert is no longer open; nothing to do


@dataclass(frozen=True)
class EscalationDecision:
    action: EscalationAction
    stage_index: int
    role: str | None


def decide_escalation(
    *,
    state: AlertState,
    pathway: Sequence[str],
    notified_stages: int,
    sla_due_at: datetime.datetime,
    now: datetime.datetime,
) -> EscalationDecision:
    """``notified_stages`` is how many pathway contacts have already been
    notified (i.e. the count of this alert's ``AlertEvent(kind="notified")``
    rows) — the next stage to try, if any, is ``pathway[notified_stages]``."""
    if state is not AlertState.OPEN:
        return EscalationDecision(EscalationAction.SETTLED, notified_stages, None)

    if notified_stages == 0:
        if not pathway:
            return EscalationDecision(EscalationAction.EXHAUSTED, 0, None)
        return EscalationDecision(EscalationAction.NOTIFY, 0, pathway[0])

    if now < sla_due_at:
        return EscalationDecision(EscalationAction.WAIT, notified_stages, None)

    if notified_stages >= len(pathway):
        return EscalationDecision(EscalationAction.EXHAUSTED, notified_stages, None)

    return EscalationDecision(EscalationAction.NOTIFY, notified_stages, pathway[notified_stages])
