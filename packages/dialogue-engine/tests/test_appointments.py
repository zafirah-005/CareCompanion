from __future__ import annotations

import pytest

from dialogue_engine.appointments import (
    AppointmentObservation,
    AppointmentOutcome,
    AppointmentSpec,
    attendance_node_id,
    build_appointment_checkin,
    missed_appointment_checkin,
    observe_appointment_checkin,
)
from dialogue_engine.engine import advance
from dialogue_engine.extraction import Extracted, FakeSlotExtractor, NotUnderstood, Refused
from dialogue_engine.graph import GraphError
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.state import CaptureState, DialogueState, SlotRecord, start

_APPT_A = AppointmentSpec(appointment_id="appt-a")
_APPT_B = AppointmentSpec(appointment_id="appt-b")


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
# build_appointment_checkin
# --------------------------------------------------------------------------- #


def test_one_node_per_appointment_in_the_given_order() -> None:
    graph = build_appointment_checkin([_APPT_A, _APPT_B])

    assert set(graph.nodes) == {attendance_node_id("appt-a"), attendance_node_id("appt-b")}
    assert graph.nodes[attendance_node_id("appt-a")].next_node_id == attendance_node_id("appt-b")
    assert graph.nodes[attendance_node_id("appt-b")].next_node_id is None


def test_an_appointment_node_uses_its_own_prompt_key_and_reask_budget() -> None:
    custom = AppointmentSpec(
        appointment_id="appt-c",
        confirm_prompt_key="appointments.confirm_attendance.lab",
        max_reasks=5,
    )
    graph = build_appointment_checkin([custom])

    node = graph.nodes[attendance_node_id("appt-c")]
    assert node.prompt_key == "appointments.confirm_attendance.lab"
    assert node.max_reasks == 5


def test_an_empty_appointment_list_builds_an_empty_graph() -> None:
    graph = build_appointment_checkin([])

    assert graph.nodes == {}
    assert graph.start_node_id is None


def test_a_duplicate_appointment_id_is_rejected() -> None:
    with pytest.raises(GraphError, match="appt-a"):
        build_appointment_checkin([_APPT_A, _APPT_A])


# --------------------------------------------------------------------------- #
# observe_appointment_checkin — the happy paths (AP-03)
# --------------------------------------------------------------------------- #


def test_confirming_attendance_is_recorded() -> None:
    graph = build_appointment_checkin([_APPT_A])
    state = advance(
        start(graph, language=SupportedLanguage.ENGLISH),
        utterance="yes I'll be there",
        extractor=FakeSlotExtractor([Extracted(value=True)]),
    ).state

    (obs,) = observe_appointment_checkin(state, appointments=[_APPT_A])

    assert obs == AppointmentObservation(
        appointment_id="appt-a", outcome=AppointmentOutcome.CONFIRMED, capture=CaptureState.VALUE
    )


def test_declining_is_recorded_as_declined_not_reschedule() -> None:
    graph = build_appointment_checkin([_APPT_A])
    state = advance(
        start(graph, language=SupportedLanguage.ENGLISH),
        utterance="no I can't make it",
        extractor=FakeSlotExtractor([Extracted(value=False)]),
    ).state

    (obs,) = observe_appointment_checkin(state, appointments=[_APPT_A])

    assert obs.outcome is AppointmentOutcome.DECLINED
    assert obs.capture is CaptureState.VALUE


def test_a_reschedule_request_is_recorded() -> None:
    graph = build_appointment_checkin([_APPT_A])
    state = advance(
        start(graph, language=SupportedLanguage.ENGLISH),
        utterance="can we move it",
        extractor=FakeSlotExtractor([Extracted(value={"reschedule": True})]),
    ).state

    (obs,) = observe_appointment_checkin(state, appointments=[_APPT_A])

    assert obs.outcome is AppointmentOutcome.RESCHEDULE_REQUESTED
    assert obs.capture is CaptureState.VALUE


def test_multiple_appointments_in_one_call_are_each_observed_independently() -> None:
    graph = build_appointment_checkin([_APPT_A, _APPT_B])
    state = start(graph, language=SupportedLanguage.ENGLISH)
    state = advance(
        state, utterance="yes", extractor=FakeSlotExtractor([Extracted(value=True)])
    ).state
    state = advance(
        state,
        utterance="reschedule",
        extractor=FakeSlotExtractor([Extracted(value={"reschedule": True})]),
    ).state

    obs_a, obs_b = observe_appointment_checkin(state, appointments=[_APPT_A, _APPT_B])

    assert obs_a.outcome is AppointmentOutcome.CONFIRMED
    assert obs_b.outcome is AppointmentOutcome.RESCHEDULE_REQUESTED


# --------------------------------------------------------------------------- #
# the three-state contract — REFUSED and NOT_CAPTURED are never guessed
# --------------------------------------------------------------------------- #


def test_a_refusal_to_answer_leaves_the_appointment_pending_not_declined() -> None:
    graph = build_appointment_checkin([_APPT_A])
    state = advance(
        start(graph, language=SupportedLanguage.ENGLISH),
        utterance="I'd rather not say",
        extractor=FakeSlotExtractor([Refused()]),
    ).state

    (obs,) = observe_appointment_checkin(state, appointments=[_APPT_A])

    assert obs.outcome is AppointmentOutcome.PENDING
    assert obs.capture is CaptureState.REFUSED


def test_reasks_exhausted_leaves_the_appointment_pending() -> None:
    graph = build_appointment_checkin([AppointmentSpec(appointment_id="appt-a", max_reasks=1)])
    state = start(graph, language=SupportedLanguage.ENGLISH)
    state = advance(state, utterance="huh", extractor=FakeSlotExtractor([NotUnderstood()])).state
    state = advance(state, utterance="what", extractor=FakeSlotExtractor([NotUnderstood()])).state

    (obs,) = observe_appointment_checkin(state, appointments=[_APPT_A])

    assert obs.outcome is AppointmentOutcome.PENDING
    assert obs.capture is CaptureState.NOT_CAPTURED


def test_an_unreached_appointment_is_pending() -> None:
    graph = build_appointment_checkin([_APPT_A, _APPT_B])
    state = start(graph, language=SupportedLanguage.ENGLISH)

    obs_a, obs_b = observe_appointment_checkin(state, appointments=[_APPT_A, _APPT_B])

    assert obs_a.outcome is AppointmentOutcome.PENDING
    assert obs_b.outcome is AppointmentOutcome.PENDING


def test_a_persisted_value_turn_with_a_malformed_payload_is_not_trusted() -> None:
    # Only reachable from a hand-assembled history — attendance_confirmation()'s
    # own validator would never produce this shape.
    graph = build_appointment_checkin([_APPT_A])
    state = DialogueState(
        graph=graph,
        current_node_id=None,
        current_reask_count=0,
        history=(_value_turn(attendance_node_id("appt-a"), {"unexpected": "shape"}),),
        language=SupportedLanguage.ENGLISH,
    )

    (obs,) = observe_appointment_checkin(state, appointments=[_APPT_A])

    assert obs.outcome is AppointmentOutcome.PENDING
    assert obs.capture is CaptureState.NOT_CAPTURED


def test_a_persisted_attending_false_payload_with_no_reschedule_key_is_not_trusted() -> None:
    # Only reachable from a hand-assembled history — attendance_confirmation()
    # never produces {"attending": False} without a "reschedule" key.
    graph = build_appointment_checkin([_APPT_A])
    state = DialogueState(
        graph=graph,
        current_node_id=None,
        current_reask_count=0,
        history=(_value_turn(attendance_node_id("appt-a"), {"attending": False}),),
        language=SupportedLanguage.ENGLISH,
    )

    (obs,) = observe_appointment_checkin(state, appointments=[_APPT_A])

    assert obs.outcome is AppointmentOutcome.PENDING
    assert obs.capture is CaptureState.NOT_CAPTURED


def test_a_persisted_value_turn_with_a_non_mapping_payload_is_not_trusted() -> None:
    # Only reachable from a hand-assembled history — attendance_confirmation()
    # itself always normalises a bare True/False into a mapping, never leaves
    # it as a bare bool.
    graph = build_appointment_checkin([_APPT_A])
    state = DialogueState(
        graph=graph,
        current_node_id=None,
        current_reask_count=0,
        history=(_value_turn(attendance_node_id("appt-a"), True),),
        language=SupportedLanguage.ENGLISH,
    )

    (obs,) = observe_appointment_checkin(state, appointments=[_APPT_A])

    assert obs.outcome is AppointmentOutcome.PENDING
    assert obs.capture is CaptureState.NOT_CAPTURED


def test_hand_assembled_refused_and_not_captured_turns_map_correctly() -> None:
    graph = build_appointment_checkin([_APPT_A, _APPT_B])
    state = DialogueState(
        graph=graph,
        current_node_id=None,
        current_reask_count=0,
        history=(
            _refused_turn(attendance_node_id("appt-a")),
            _not_captured_turn(attendance_node_id("appt-b")),
        ),
        language=SupportedLanguage.ENGLISH,
    )

    obs_a, obs_b = observe_appointment_checkin(state, appointments=[_APPT_A, _APPT_B])

    assert obs_a.capture is CaptureState.REFUSED
    assert obs_b.outcome is AppointmentOutcome.PENDING
    assert obs_b.capture is CaptureState.NOT_CAPTURED


# --------------------------------------------------------------------------- #
# missed_appointment_checkin — a call that never reached the appointments section
# --------------------------------------------------------------------------- #


def test_a_missed_call_records_every_due_appointment_pending() -> None:
    observations = missed_appointment_checkin([_APPT_A, _APPT_B])

    assert all(o.outcome is AppointmentOutcome.PENDING for o in observations)
    assert all(o.capture is CaptureState.NOT_CAPTURED for o in observations)


def test_a_missed_call_with_no_due_appointments_is_empty() -> None:
    assert missed_appointment_checkin([]) == ()
