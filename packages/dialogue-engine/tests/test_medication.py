from __future__ import annotations

import datetime

from dialogue_engine.engine import advance
from dialogue_engine.extraction import Extracted, FakeSlotExtractor, NotUnderstood, Refused
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.medication import (
    CAP_REACHED_REASON,
    DECLINED_TO_ANSWER_REASON,
    WINDOW_ELAPSED_REASON,
    DeferralGranted,
    DeferralRefused,
    DoseObservation,
    DoseOutcome,
    DoseSpec,
    build_medication_checkin,
    confirm_node_id,
    decide_deferral,
    missed_medication_checkin,
    observe_medication_checkin,
)
from dialogue_engine.state import CaptureState, DialogueState, SlotRecord, start

_DOSE_A = DoseSpec(dose_event_id="dose-a")
_DOSE_B = DoseSpec(dose_event_id="dose-b")


def _value_turn(node_id: str, value: object) -> SlotRecord:
    return SlotRecord(
        node_id=node_id,
        slot=node_id,
        raw_utterance="whatever",
        normalised_value=value,  # type: ignore[arg-type]
        capture=CaptureState.VALUE,
        reask_count=0,
        terminal=True,
    )


def _refused_turn(node_id: str) -> SlotRecord:
    return SlotRecord(
        node_id=node_id,
        slot=node_id,
        raw_utterance="I'd rather not say",
        normalised_value=None,
        capture=CaptureState.REFUSED,
        reask_count=0,
        terminal=True,
    )


def _not_captured_turn(node_id: str) -> SlotRecord:
    return SlotRecord(
        node_id=node_id,
        slot=node_id,
        raw_utterance="huh?",
        normalised_value=None,
        capture=CaptureState.NOT_CAPTURED,
        reask_count=2,
        terminal=True,
    )


# --------------------------------------------------------------------------- #
# build_medication_checkin
# --------------------------------------------------------------------------- #


def test_one_node_per_dose_in_the_given_order() -> None:
    graph = build_medication_checkin([_DOSE_A, _DOSE_B])

    assert set(graph.nodes) == {confirm_node_id("dose-a"), confirm_node_id("dose-b")}
    assert graph.nodes[confirm_node_id("dose-a")].next_node_id == confirm_node_id("dose-b")
    assert graph.nodes[confirm_node_id("dose-b")].next_node_id is None


def test_a_dose_node_uses_its_own_prompt_key_and_reask_budget() -> None:
    custom = DoseSpec(
        dose_event_id="dose-c", confirm_prompt_key="medication.confirm_taken.evening", max_reasks=5
    )
    graph = build_medication_checkin([custom])

    node = graph.nodes[confirm_node_id("dose-c")]
    assert node.prompt_key == "medication.confirm_taken.evening"
    assert node.max_reasks == 5


def test_an_empty_dose_list_builds_an_empty_graph() -> None:
    graph = build_medication_checkin([])

    assert graph.nodes == {}
    assert graph.start_node_id is None


# --------------------------------------------------------------------------- #
# observe_medication_checkin — the happy paths (MD-12/13/14)
# --------------------------------------------------------------------------- #


def test_confirming_taken_is_recorded_with_no_reason() -> None:
    graph = build_medication_checkin([_DOSE_A])
    state = advance(
        start(graph, language=SupportedLanguage.ENGLISH),
        utterance="yes I took it",
        extractor=FakeSlotExtractor([Extracted(value=True)]),
    ).state

    (obs,) = observe_medication_checkin(state, doses=[_DOSE_A])

    assert obs == DoseObservation(
        dose_event_id="dose-a", outcome=DoseOutcome.TAKEN, reason=None, capture=CaptureState.VALUE
    )


def test_a_stated_reason_is_recorded_as_missed() -> None:
    graph = build_medication_checkin([_DOSE_A])
    state = advance(
        start(graph, language=SupportedLanguage.ENGLISH),
        utterance="I forgot",
        extractor=FakeSlotExtractor([Extracted(value={"reason": "I forgot"})]),
    ).state

    (obs,) = observe_medication_checkin(state, doses=[_DOSE_A])

    assert obs == DoseObservation(
        dose_event_id="dose-a",
        outcome=DoseOutcome.MISSED,
        reason="I forgot",
        capture=CaptureState.VALUE,
    )


def test_a_defer_request_is_recorded_as_deferral_requested_with_no_reason() -> None:
    graph = build_medication_checkin([_DOSE_A])
    state = advance(
        start(graph, language=SupportedLanguage.ENGLISH),
        utterance="remind me later",
        extractor=FakeSlotExtractor([Extracted(value={"defer": True})]),
    ).state

    (obs,) = observe_medication_checkin(state, doses=[_DOSE_A])

    assert obs == DoseObservation(
        dose_event_id="dose-a",
        outcome=DoseOutcome.DEFERRAL_REQUESTED,
        reason=None,
        capture=CaptureState.VALUE,
    )


def test_multiple_doses_in_one_call_are_each_observed_independently() -> None:
    graph = build_medication_checkin([_DOSE_A, _DOSE_B])
    state = start(graph, language=SupportedLanguage.ENGLISH)
    state = advance(
        state, utterance="yes", extractor=FakeSlotExtractor([Extracted(value=True)])
    ).state
    state = advance(
        state,
        utterance="I forgot",
        extractor=FakeSlotExtractor([Extracted(value={"reason": "I forgot"})]),
    ).state

    obs_a, obs_b = observe_medication_checkin(state, doses=[_DOSE_A, _DOSE_B])

    assert obs_a.outcome is DoseOutcome.TAKEN
    assert obs_b.outcome is DoseOutcome.MISSED
    assert obs_b.reason == "I forgot"


# --------------------------------------------------------------------------- #
# the three-state contract — REFUSED and NOT_CAPTURED are never guessed
# --------------------------------------------------------------------------- #


def test_a_refusal_to_say_leaves_the_dose_pending_not_missed() -> None:
    graph = build_medication_checkin([_DOSE_A])
    state = advance(
        start(graph, language=SupportedLanguage.ENGLISH),
        utterance="I'd rather not say",
        extractor=FakeSlotExtractor([Refused()]),
    ).state

    (obs,) = observe_medication_checkin(state, doses=[_DOSE_A])

    assert obs.outcome is DoseOutcome.PENDING
    assert obs.reason == DECLINED_TO_ANSWER_REASON
    assert obs.capture is CaptureState.REFUSED


def test_reasks_exhausted_leaves_the_dose_pending_with_no_reason() -> None:
    graph = build_medication_checkin([DoseSpec(dose_event_id="dose-a", max_reasks=1)])
    state = start(graph, language=SupportedLanguage.ENGLISH)
    state = advance(state, utterance="huh", extractor=FakeSlotExtractor([NotUnderstood()])).state
    state = advance(state, utterance="what", extractor=FakeSlotExtractor([NotUnderstood()])).state

    (obs,) = observe_medication_checkin(state, doses=[_DOSE_A])

    assert obs.outcome is DoseOutcome.PENDING
    assert obs.reason is None
    assert obs.capture is CaptureState.NOT_CAPTURED


def test_an_unreached_dose_is_pending() -> None:
    graph = build_medication_checkin([_DOSE_A, _DOSE_B])
    state = start(graph, language=SupportedLanguage.ENGLISH)

    obs_a, obs_b = observe_medication_checkin(state, doses=[_DOSE_A, _DOSE_B])

    assert obs_a.outcome is DoseOutcome.PENDING
    assert obs_b.outcome is DoseOutcome.PENDING


def test_a_persisted_value_turn_with_a_malformed_payload_is_not_trusted() -> None:
    # Only reachable from a hand-assembled history — dose_confirmation()'s own
    # validator would never produce this shape.
    graph = build_medication_checkin([_DOSE_A])
    state = DialogueState(
        graph=graph,
        current_node_id=None,
        current_reask_count=0,
        history=(_value_turn(confirm_node_id("dose-a"), {"unexpected": "shape"}),),
        language=SupportedLanguage.ENGLISH,
    )

    (obs,) = observe_medication_checkin(state, doses=[_DOSE_A])

    assert obs.outcome is DoseOutcome.PENDING
    assert obs.capture is CaptureState.NOT_CAPTURED


def test_a_persisted_taken_false_payload_with_neither_defer_nor_reason_is_not_trusted() -> None:
    # Only reachable from a hand-assembled history — dose_confirmation() never
    # produces {"taken": False} without either "defer" or a stated "reason".
    graph = build_medication_checkin([_DOSE_A])
    state = DialogueState(
        graph=graph,
        current_node_id=None,
        current_reask_count=0,
        history=(_value_turn(confirm_node_id("dose-a"), {"taken": False}),),
        language=SupportedLanguage.ENGLISH,
    )

    (obs,) = observe_medication_checkin(state, doses=[_DOSE_A])

    assert obs.outcome is DoseOutcome.PENDING
    assert obs.capture is CaptureState.NOT_CAPTURED


def test_hand_assembled_refused_and_not_captured_turns_map_correctly() -> None:
    graph = build_medication_checkin([_DOSE_A, _DOSE_B])
    state = DialogueState(
        graph=graph,
        current_node_id=None,
        current_reask_count=0,
        history=(
            _refused_turn(confirm_node_id("dose-a")),
            _not_captured_turn(confirm_node_id("dose-b")),
        ),
        language=SupportedLanguage.ENGLISH,
    )

    obs_a, obs_b = observe_medication_checkin(state, doses=[_DOSE_A, _DOSE_B])

    assert obs_a.reason == DECLINED_TO_ANSWER_REASON
    assert obs_b.outcome is DoseOutcome.PENDING
    assert obs_b.reason is None


# --------------------------------------------------------------------------- #
# missed_medication_checkin — a call that never reached the medication section
# --------------------------------------------------------------------------- #


def test_a_missed_call_records_every_due_dose_pending() -> None:
    observations = missed_medication_checkin([_DOSE_A, _DOSE_B])

    assert all(o.outcome is DoseOutcome.PENDING for o in observations)
    assert all(o.reason is None for o in observations)
    assert all(o.capture is CaptureState.NOT_CAPTURED for o in observations)


def test_a_missed_call_with_no_due_doses_is_empty() -> None:
    assert missed_medication_checkin([]) == ()


# --------------------------------------------------------------------------- #
# decide_deferral (MD-14) — pure, clock-as-parameter
# --------------------------------------------------------------------------- #


class TestDecideDeferral:
    _SCHEDULED_FOR = datetime.datetime(2026, 9, 6, 8, 0, tzinfo=datetime.UTC)

    def test_grants_a_reschedule_within_the_window(self) -> None:
        decision = decide_deferral(
            requested_at=self._SCHEDULED_FOR + datetime.timedelta(minutes=5),
            scheduled_for=self._SCHEDULED_FOR,
            deferral_window_minutes=60,
            deferral_count_so_far=0,
            max_deferrals=2,
        )

        assert isinstance(decision, DeferralGranted)
        assert decision.new_scheduled_for == self._SCHEDULED_FOR + datetime.timedelta(minutes=35)

    def test_refuses_once_the_cap_is_reached(self) -> None:
        decision = decide_deferral(
            requested_at=self._SCHEDULED_FOR + datetime.timedelta(minutes=5),
            scheduled_for=self._SCHEDULED_FOR,
            deferral_window_minutes=60,
            deferral_count_so_far=2,
            max_deferrals=2,
        )

        assert decision == DeferralRefused(reason=CAP_REACHED_REASON)

    def test_refuses_once_the_window_has_elapsed(self) -> None:
        decision = decide_deferral(
            requested_at=self._SCHEDULED_FOR + datetime.timedelta(minutes=60),
            scheduled_for=self._SCHEDULED_FOR,
            deferral_window_minutes=60,
            deferral_count_so_far=0,
            max_deferrals=2,
        )

        assert decision == DeferralRefused(reason=WINDOW_ELAPSED_REASON)

    def test_a_granted_reschedule_never_exceeds_the_windows_end(self) -> None:
        # Requested with only 10 minutes left in the window, but the default
        # reschedule interval is 30 minutes — must be capped at the window end,
        # not overshoot it.
        requested_at = self._SCHEDULED_FOR + datetime.timedelta(minutes=50)
        decision = decide_deferral(
            requested_at=requested_at,
            scheduled_for=self._SCHEDULED_FOR,
            deferral_window_minutes=60,
            deferral_count_so_far=0,
            max_deferrals=2,
        )

        assert decision == DeferralGranted(
            new_scheduled_for=self._SCHEDULED_FOR + datetime.timedelta(minutes=60)
        )

    def test_a_custom_reschedule_interval_is_honoured(self) -> None:
        decision = decide_deferral(
            requested_at=self._SCHEDULED_FOR,
            scheduled_for=self._SCHEDULED_FOR,
            deferral_window_minutes=120,
            deferral_count_so_far=0,
            max_deferrals=2,
            reschedule_after_minutes=15,
        )

        assert decision == DeferralGranted(
            new_scheduled_for=self._SCHEDULED_FOR + datetime.timedelta(minutes=15)
        )

    def test_the_clock_is_a_parameter_not_read_internally(self) -> None:
        # Calling twice with different requested_at values and everything else
        # held fixed must be able to cross the window boundary deterministically
        # — proof there is no hidden datetime.now() dependency.
        just_inside = decide_deferral(
            requested_at=self._SCHEDULED_FOR + datetime.timedelta(minutes=59),
            scheduled_for=self._SCHEDULED_FOR,
            deferral_window_minutes=60,
            deferral_count_so_far=0,
            max_deferrals=2,
        )
        just_outside = decide_deferral(
            requested_at=self._SCHEDULED_FOR + datetime.timedelta(minutes=61),
            scheduled_for=self._SCHEDULED_FOR,
            deferral_window_minutes=60,
            deferral_count_so_far=0,
            max_deferrals=2,
        )

        assert isinstance(just_inside, DeferralGranted)
        assert isinstance(just_outside, DeferralRefused)
