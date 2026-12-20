from __future__ import annotations

import pytest

from dialogue_engine.engine import advance
from dialogue_engine.extraction import Extracted, FakeSlotExtractor, Refused
from dialogue_engine.graph import GraphError
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.state import CaptureState, DialogueState, SlotRecord, start
from dialogue_engine.vitals import (
    VitalObservation,
    VitalSpec,
    build_vitals_checkin,
    capture_node_id,
    confirm_node_id,
    missed_vitals_checkin,
    observe_vitals_checkin,
)

_BP = VitalSpec(vital_reading_id="reading-a", plausible_min=90, plausible_max=140)
_SPO2 = VitalSpec(vital_reading_id="reading-b", plausible_min=90, plausible_max=100)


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


# --------------------------------------------------------------------------- #
# build_vitals_checkin
# --------------------------------------------------------------------------- #


def test_two_nodes_per_vital_capture_then_confirm_in_order() -> None:
    graph = build_vitals_checkin([_BP, _SPO2])

    assert set(graph.nodes) == {
        capture_node_id("reading-a"),
        confirm_node_id("reading-a"),
        capture_node_id("reading-b"),
        confirm_node_id("reading-b"),
    }
    assert graph.start_node_id == capture_node_id("reading-a")
    assert graph.nodes[capture_node_id("reading-a")].next_node_id == confirm_node_id("reading-a")
    assert graph.nodes[confirm_node_id("reading-a")].next_node_id == capture_node_id("reading-b")
    assert graph.nodes[capture_node_id("reading-b")].next_node_id == confirm_node_id("reading-b")
    assert graph.nodes[confirm_node_id("reading-b")].next_node_id is None


def test_a_vital_node_uses_its_own_prompt_keys_and_reask_budget() -> None:
    custom = VitalSpec(
        vital_reading_id="reading-c",
        plausible_min=36.0,
        plausible_max=38.0,
        capture_prompt_key="vitals.capture.temperature",
        confirm_prompt_key="vitals.confirm_readback.temperature",
        max_reasks=5,
    )
    graph = build_vitals_checkin([custom])

    capture = graph.nodes[capture_node_id("reading-c")]
    confirm = graph.nodes[confirm_node_id("reading-c")]
    assert capture.prompt_key == "vitals.capture.temperature"
    assert capture.max_reasks == 5
    assert confirm.prompt_key == "vitals.confirm_readback.temperature"
    assert confirm.max_reasks == 5


def test_an_empty_vitals_list_builds_an_empty_graph() -> None:
    graph = build_vitals_checkin([])

    assert graph.nodes == {}
    assert graph.start_node_id is None


def test_a_duplicate_vital_reading_id_is_rejected() -> None:
    with pytest.raises(GraphError, match="reading-a"):
        build_vitals_checkin([_BP, _BP])


# --------------------------------------------------------------------------- #
# observe_vitals_checkin — the happy path (VT-01)
# --------------------------------------------------------------------------- #


def test_a_confirmed_reading_is_recorded_as_a_value() -> None:
    graph = build_vitals_checkin([_BP])
    state = start(graph, language=SupportedLanguage.ENGLISH)
    state = advance(
        state, utterance="120", extractor=FakeSlotExtractor([Extracted(value=120)])
    ).state
    state = advance(
        state, utterance="yes that's right", extractor=FakeSlotExtractor([Extracted(value=True)])
    ).state

    (obs,) = observe_vitals_checkin(state, vitals=[_BP])

    assert obs == VitalObservation(
        vital_reading_id="reading-a",
        capture=CaptureState.VALUE,
        value=120,
        confirmed_by_readback=True,
    )


def test_a_declined_readback_is_not_recorded_as_a_value() -> None:
    graph = build_vitals_checkin([_BP])
    state = start(graph, language=SupportedLanguage.ENGLISH)
    state = advance(
        state, utterance="120", extractor=FakeSlotExtractor([Extracted(value=120)])
    ).state
    state = advance(
        state,
        utterance="no that's not right",
        extractor=FakeSlotExtractor([Extracted(value=False)]),
    ).state

    (obs,) = observe_vitals_checkin(state, vitals=[_BP])

    assert obs.capture is CaptureState.NOT_CAPTURED
    assert obs.value is None
    assert obs.confirmed_by_readback is False


def test_multiple_vitals_in_one_call_are_each_observed_independently() -> None:
    graph = build_vitals_checkin([_BP, _SPO2])
    state = start(graph, language=SupportedLanguage.ENGLISH)
    state = advance(
        state, utterance="120", extractor=FakeSlotExtractor([Extracted(value=120)])
    ).state
    state = advance(
        state, utterance="yes", extractor=FakeSlotExtractor([Extracted(value=True)])
    ).state
    state = advance(state, utterance="96", extractor=FakeSlotExtractor([Extracted(value=96)])).state
    state = advance(
        state, utterance="no", extractor=FakeSlotExtractor([Extracted(value=False)])
    ).state

    obs_a, obs_b = observe_vitals_checkin(state, vitals=[_BP, _SPO2])

    assert obs_a.capture is CaptureState.VALUE
    assert obs_a.value == 120
    assert obs_b.capture is CaptureState.NOT_CAPTURED
    assert obs_b.value is None


# --------------------------------------------------------------------------- #
# the three-state contract, and the confirm turn being ignored when there is
# nothing to confirm
# --------------------------------------------------------------------------- #


def test_a_refusal_to_state_the_reading_leaves_no_value_and_ignores_any_confirm_answer() -> None:
    graph = build_vitals_checkin([_BP])
    state = start(graph, language=SupportedLanguage.ENGLISH)
    state = advance(
        state, utterance="I'd rather not say", extractor=FakeSlotExtractor([Refused()])
    ).state
    # Whatever comes next lands on the confirm node — its answer must be
    # irrelevant, since there was nothing captured to read back.
    state = advance(
        state, utterance="yes", extractor=FakeSlotExtractor([Extracted(value=True)])
    ).state

    (obs,) = observe_vitals_checkin(state, vitals=[_BP])

    assert obs.capture is CaptureState.REFUSED
    assert obs.value is None
    assert obs.confirmed_by_readback is False


def test_an_implausible_reading_exhausting_reasks_ignores_any_confirm_answer() -> None:
    # VT-02: an implausible value fails the capture node's validator and is
    # re-asked by engine.advance()'s existing policy, then NOT_CAPTURED — no
    # escalation. Proves the confirm node's answer is then irrelevant.
    spec = VitalSpec(
        vital_reading_id="reading-a", plausible_min=90, plausible_max=140, max_reasks=1
    )
    graph = build_vitals_checkin([spec])
    state = start(graph, language=SupportedLanguage.ENGLISH)
    state = advance(
        state, utterance="two hundred", extractor=FakeSlotExtractor([Extracted(value=200)])
    ).state
    assert state.current_node_id == capture_node_id("reading-a")  # still on capture: re-ask #1
    state = advance(
        state, utterance="still two hundred", extractor=FakeSlotExtractor([Extracted(value=200)])
    ).state
    assert state.current_node_id == confirm_node_id("reading-a")  # reasks exhausted, moved on

    state = advance(
        state, utterance="yes", extractor=FakeSlotExtractor([Extracted(value=True)])
    ).state

    (obs,) = observe_vitals_checkin(state, vitals=[spec])

    assert obs.capture is CaptureState.NOT_CAPTURED
    assert obs.value is None
    assert obs.confirmed_by_readback is False


def test_an_unreached_vital_is_not_captured() -> None:
    graph = build_vitals_checkin([_BP, _SPO2])
    state = start(graph, language=SupportedLanguage.ENGLISH)

    obs_a, obs_b = observe_vitals_checkin(state, vitals=[_BP, _SPO2])

    assert obs_a.capture is CaptureState.NOT_CAPTURED
    assert obs_b.capture is CaptureState.NOT_CAPTURED


def test_a_persisted_value_turn_with_a_non_numeric_payload_is_not_trusted() -> None:
    # Only reachable from a hand-assembled history — numeric_range()'s own
    # validator would never produce this shape.
    graph = build_vitals_checkin([_BP])
    state = DialogueState(
        graph=graph,
        current_node_id=None,
        current_reask_count=0,
        history=(
            _value_turn(capture_node_id("reading-a"), "not a number"),
            _value_turn(confirm_node_id("reading-a"), True),
        ),
        language=SupportedLanguage.ENGLISH,
    )

    (obs,) = observe_vitals_checkin(state, vitals=[_BP])

    assert obs.capture is CaptureState.NOT_CAPTURED
    assert obs.value is None


def test_a_persisted_value_turn_with_a_bool_payload_is_not_trusted() -> None:
    # Guards against a yes/no answer silently reading as a numeric 0/1 vital —
    # only reachable from a hand-assembled history, since numeric_range()
    # itself rejects bools.
    graph = build_vitals_checkin([_BP])
    state = DialogueState(
        graph=graph,
        current_node_id=None,
        current_reask_count=0,
        history=(
            _value_turn(capture_node_id("reading-a"), True),
            _value_turn(confirm_node_id("reading-a"), True),
        ),
        language=SupportedLanguage.ENGLISH,
    )

    (obs,) = observe_vitals_checkin(state, vitals=[_BP])

    assert obs.capture is CaptureState.NOT_CAPTURED
    assert obs.value is None


def test_hand_assembled_refused_capture_ignores_a_hand_assembled_confirm_value() -> None:
    graph = build_vitals_checkin([_BP])
    state = DialogueState(
        graph=graph,
        current_node_id=None,
        current_reask_count=0,
        history=(
            _refused_turn(capture_node_id("reading-a")),
            _value_turn(confirm_node_id("reading-a"), True),
        ),
        language=SupportedLanguage.ENGLISH,
    )

    (obs,) = observe_vitals_checkin(state, vitals=[_BP])

    assert obs.capture is CaptureState.REFUSED
    assert obs.value is None
    assert obs.confirmed_by_readback is False


# --------------------------------------------------------------------------- #
# missed_vitals_checkin — a call that never happened
# --------------------------------------------------------------------------- #


def test_a_missed_call_records_every_due_vital_not_captured() -> None:
    observations = missed_vitals_checkin([_BP, _SPO2])

    assert all(o.capture is CaptureState.NOT_CAPTURED for o in observations)
    assert all(o.value is None for o in observations)
    assert all(o.confirmed_by_readback is False for o in observations)


def test_a_missed_call_with_no_due_vitals_is_empty() -> None:
    assert missed_vitals_checkin([]) == ()
