"""Pure preflight-gate tests, including the one exception CLAUDE.md and the
3.3 brief require to be explicit and tested: a "don't call now" request never
suppresses a safety-critical contact.
"""

from __future__ import annotations

import datetime

from care_api.db.enums import CallDisposition
from scheduler.gating import GateAction, GateReason, check_gate

_NOW = datetime.datetime(2026, 9, 10, 10, 0, tzinfo=datetime.UTC)
_WINDOW_END = _NOW + datetime.timedelta(hours=8)


def test_proceeds_when_nothing_blocks_the_call() -> None:
    result = check_gate(
        now=_NOW,
        window_end=_WINDOW_END,
        voice_contact_consented=True,
        data_processing_consented=True,
        dnd_until=None,
        deferred_until=None,
        is_safety_critical=False,
    )
    assert result.action is GateAction.PROCEED
    assert result.disposition is None


def test_withdrawn_consent_stops_for_today_regardless_of_anything_else() -> None:
    result = check_gate(
        now=_NOW,
        window_end=_WINDOW_END,
        voice_contact_consented=False,
        data_processing_consented=True,
        dnd_until=None,
        deferred_until=None,
        is_safety_critical=False,
    )
    assert result.action is GateAction.STOP_FOR_TODAY
    assert result.reason is GateReason.NO_CONSENT
    assert result.disposition is CallDisposition.SKIPPED_NO_CONSENT


def test_withdrawn_data_processing_consent_stops_for_today_too() -> None:
    """4.3: voice_contact and data_processing are both unconditionally
    required (activation._ALWAYS_REQUIRED_PURPOSES) — withdrawing either one
    gates a call the same way as withdrawing voice_contact."""
    result = check_gate(
        now=_NOW,
        window_end=_WINDOW_END,
        voice_contact_consented=True,
        data_processing_consented=False,
        dnd_until=None,
        deferred_until=None,
        is_safety_critical=False,
    )
    assert result.action is GateAction.STOP_FOR_TODAY
    assert result.reason is GateReason.NO_CONSENT
    assert result.disposition is CallDisposition.SKIPPED_NO_CONSENT


def test_dnd_waits_until_it_clears_if_still_inside_the_window() -> None:
    dnd_until = _NOW + datetime.timedelta(hours=1)
    result = check_gate(
        now=_NOW,
        window_end=_WINDOW_END,
        voice_contact_consented=True,
        data_processing_consented=True,
        dnd_until=dnd_until,
        deferred_until=None,
        is_safety_critical=False,
    )
    assert result.action is GateAction.WAIT
    assert result.reason is GateReason.DND
    assert result.disposition is CallDisposition.SKIPPED_DND
    assert result.resume_at == dnd_until


def test_dnd_extending_past_window_close_stops_for_today() -> None:
    result = check_gate(
        now=_NOW,
        window_end=_WINDOW_END,
        voice_contact_consented=True,
        data_processing_consented=True,
        dnd_until=_WINDOW_END + datetime.timedelta(hours=1),
        deferred_until=None,
        is_safety_critical=False,
    )
    assert result.action is GateAction.STOP_FOR_TODAY
    assert result.reason is GateReason.DND


def test_ordinary_deferral_waits_within_the_window() -> None:
    deferred_until = _NOW + datetime.timedelta(minutes=45)
    result = check_gate(
        now=_NOW,
        window_end=_WINDOW_END,
        voice_contact_consented=True,
        data_processing_consented=True,
        dnd_until=None,
        deferred_until=deferred_until,
        is_safety_critical=False,
    )
    assert result.action is GateAction.WAIT
    assert result.reason is GateReason.DEFERRED
    assert result.disposition is CallDisposition.SKIPPED_DEFERRED
    assert result.resume_at == deferred_until


def test_deferral_extending_past_window_close_stops_for_today() -> None:
    result = check_gate(
        now=_NOW,
        window_end=_WINDOW_END,
        voice_contact_consented=True,
        data_processing_consented=True,
        dnd_until=None,
        deferred_until=_WINDOW_END + datetime.timedelta(hours=1),
        is_safety_critical=False,
    )
    assert result.action is GateAction.STOP_FOR_TODAY
    assert result.reason is GateReason.DEFERRED


def test_safety_critical_contact_overrides_an_ordinary_deferral() -> None:
    """The one exception: a deferral request must never suppress a
    safety-critical contact."""
    result = check_gate(
        now=_NOW,
        window_end=_WINDOW_END,
        voice_contact_consented=True,
        data_processing_consented=True,
        dnd_until=None,
        deferred_until=_NOW + datetime.timedelta(minutes=5),
        is_safety_critical=True,
    )
    assert result.action is GateAction.STOP_FOR_TODAY
    assert result.reason is GateReason.SAFETY_CRITICAL_OVERRIDE
    assert result.disposition is CallDisposition.SKIPPED_DEFERRED


def test_safety_critical_override_only_applies_while_deferred() -> None:
    """Being safety-critical alone doesn't change gate behaviour — only
    combined with an active deferral does the override branch fire."""
    result = check_gate(
        now=_NOW,
        window_end=_WINDOW_END,
        voice_contact_consented=True,
        data_processing_consented=True,
        dnd_until=None,
        deferred_until=None,
        is_safety_critical=True,
    )
    assert result.action is GateAction.PROCEED


def test_consent_is_checked_before_deferral_or_dnd() -> None:
    result = check_gate(
        now=_NOW,
        window_end=_WINDOW_END,
        voice_contact_consented=False,
        data_processing_consented=True,
        dnd_until=_NOW + datetime.timedelta(minutes=10),
        deferred_until=_NOW + datetime.timedelta(minutes=10),
        is_safety_critical=True,
    )
    assert result.reason is GateReason.NO_CONSENT
