from __future__ import annotations

import datetime

import pytest

from care_api.db.enums import AlertState
from notifier.escalation import EscalationAction, decide_escalation

_NOW = datetime.datetime(2026, 9, 9, 10, 0, tzinfo=datetime.UTC)
_DUE = _NOW + datetime.timedelta(minutes=30)
_PATHWAY = ("caregiver", "treating_doctor")


def test_first_notification_targets_the_first_pathway_stage() -> None:
    decision = decide_escalation(
        state=AlertState.OPEN, pathway=_PATHWAY, notified_stages=0, sla_due_at=_DUE, now=_NOW
    )
    assert decision.action is EscalationAction.NOTIFY
    assert decision.stage_index == 0
    assert decision.role == "caregiver"


def test_empty_pathway_is_exhausted_immediately() -> None:
    decision = decide_escalation(
        state=AlertState.OPEN, pathway=(), notified_stages=0, sla_due_at=_DUE, now=_NOW
    )
    assert decision.action is EscalationAction.EXHAUSTED


def test_waits_while_sla_has_not_expired() -> None:
    decision = decide_escalation(
        state=AlertState.OPEN,
        pathway=_PATHWAY,
        notified_stages=1,
        sla_due_at=_DUE,
        now=_NOW,
    )
    assert decision.action is EscalationAction.WAIT


def test_escalates_to_the_next_stage_once_sla_expires() -> None:
    decision = decide_escalation(
        state=AlertState.OPEN,
        pathway=_PATHWAY,
        notified_stages=1,
        sla_due_at=_DUE,
        now=_DUE,
    )
    assert decision.action is EscalationAction.NOTIFY
    assert decision.stage_index == 1
    assert decision.role == "treating_doctor"


def test_exhausted_once_every_stage_has_been_tried() -> None:
    decision = decide_escalation(
        state=AlertState.OPEN,
        pathway=_PATHWAY,
        notified_stages=2,
        sla_due_at=_DUE,
        now=_DUE,
    )
    assert decision.action is EscalationAction.EXHAUSTED
    assert decision.role is None


@pytest.mark.parametrize("state", [AlertState.ACKNOWLEDGED, AlertState.ACTIONED, AlertState.CLOSED])
def test_settled_once_the_alert_is_no_longer_open(state: AlertState) -> None:
    decision = decide_escalation(
        state=state, pathway=_PATHWAY, notified_stages=1, sla_due_at=_DUE, now=_DUE
    )
    assert decision.action is EscalationAction.SETTLED
