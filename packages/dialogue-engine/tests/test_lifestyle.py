from __future__ import annotations

import pytest

from dialogue_engine.engine import advance
from dialogue_engine.extraction import Extracted, FakeSlotExtractor, NotUnderstood, Refused
from dialogue_engine.graph import GraphError
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.lifestyle import (
    ActivityObservation,
    ActivityOutcome,
    ActivitySpec,
    build_lifestyle_checkin,
    completion_node_id,
    missed_lifestyle_checkin,
    observe_lifestyle_checkin,
)
from dialogue_engine.state import CaptureState, DialogueState, SlotRecord, start

_MEAL = ActivitySpec(
    activity_event_id="event-a", kind="meal", completion_prompt_key="lifestyle.meal.prompt"
)
_PHYSIO = ActivitySpec(
    activity_event_id="event-b",
    kind="physiotherapy",
    completion_prompt_key="lifestyle.physiotherapy.prompt",
)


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
# build_lifestyle_checkin
# --------------------------------------------------------------------------- #


def test_one_node_per_activity_in_the_given_order() -> None:
    graph = build_lifestyle_checkin([_MEAL, _PHYSIO])

    assert set(graph.nodes) == {completion_node_id("event-a"), completion_node_id("event-b")}
    assert graph.nodes[completion_node_id("event-a")].next_node_id == completion_node_id("event-b")
    assert graph.nodes[completion_node_id("event-b")].next_node_id is None


def test_an_activity_node_uses_its_own_prompt_key_and_reask_budget() -> None:
    custom = ActivitySpec(
        activity_event_id="event-c",
        kind="hydration",
        completion_prompt_key="lifestyle.hydration.prompt",
        max_reasks=5,
    )
    graph = build_lifestyle_checkin([custom])

    node = graph.nodes[completion_node_id("event-c")]
    assert node.prompt_key == "lifestyle.hydration.prompt"
    assert node.max_reasks == 5


def test_an_empty_activity_list_builds_an_empty_graph() -> None:
    graph = build_lifestyle_checkin([])

    assert graph.nodes == {}
    assert graph.start_node_id is None


def test_a_duplicate_activity_event_id_is_rejected() -> None:
    with pytest.raises(GraphError, match="event-a"):
        build_lifestyle_checkin([_MEAL, _MEAL])


# --------------------------------------------------------------------------- #
# observe_lifestyle_checkin — the happy paths (LS-07)
# --------------------------------------------------------------------------- #


def test_a_bare_completion_is_recorded_with_no_detail() -> None:
    graph = build_lifestyle_checkin([_MEAL])
    state = advance(
        start(graph, language=SupportedLanguage.ENGLISH),
        utterance="yes I ate",
        extractor=FakeSlotExtractor([Extracted(value=True)]),
    ).state

    (obs,) = observe_lifestyle_checkin(state, activities=[_MEAL])

    assert obs == ActivityObservation(
        activity_event_id="event-a",
        outcome=ActivityOutcome.COMPLETED,
        detail=None,
        capture=CaptureState.VALUE,
    )


def test_a_completion_with_pain_detail_keeps_the_detail() -> None:
    graph = build_lifestyle_checkin([_PHYSIO])
    state = advance(
        start(graph, language=SupportedLanguage.ENGLISH),
        utterance="did it, but it hurt",
        extractor=FakeSlotExtractor([Extracted(value={"completed": True, "detail": {"pain": 4}})]),
    ).state

    (obs,) = observe_lifestyle_checkin(state, activities=[_PHYSIO])

    assert obs.outcome is ActivityOutcome.COMPLETED
    assert obs.detail == {"pain": 4}
    assert obs.capture is CaptureState.VALUE


def test_a_non_completion_with_a_stated_reason_is_recorded() -> None:
    graph = build_lifestyle_checkin([_MEAL])
    state = advance(
        start(graph, language=SupportedLanguage.ENGLISH),
        utterance="wasn't hungry",
        extractor=FakeSlotExtractor(
            [Extracted(value={"completed": False, "reason": "not hungry"})]
        ),
    ).state

    (obs,) = observe_lifestyle_checkin(state, activities=[_MEAL])

    assert obs.outcome is ActivityOutcome.NOT_COMPLETED
    assert obs.detail == {"reason": "not hungry"}


def test_a_bare_non_completion_has_no_detail() -> None:
    graph = build_lifestyle_checkin([_MEAL])
    state = advance(
        start(graph, language=SupportedLanguage.ENGLISH),
        utterance="no",
        extractor=FakeSlotExtractor([Extracted(value={"completed": False})]),
    ).state

    (obs,) = observe_lifestyle_checkin(state, activities=[_MEAL])

    assert obs.outcome is ActivityOutcome.NOT_COMPLETED
    assert obs.detail is None


def test_multiple_activities_in_one_call_are_each_observed_independently() -> None:
    graph = build_lifestyle_checkin([_MEAL, _PHYSIO])
    state = start(graph, language=SupportedLanguage.ENGLISH)
    state = advance(
        state, utterance="yes", extractor=FakeSlotExtractor([Extracted(value=True)])
    ).state
    state = advance(
        state,
        utterance="no",
        extractor=FakeSlotExtractor([Extracted(value={"completed": False})]),
    ).state

    obs_a, obs_b = observe_lifestyle_checkin(state, activities=[_MEAL, _PHYSIO])

    assert obs_a.outcome is ActivityOutcome.COMPLETED
    assert obs_b.outcome is ActivityOutcome.NOT_COMPLETED


# --------------------------------------------------------------------------- #
# the three-state contract — REFUSED and NOT_CAPTURED are never guessed
# --------------------------------------------------------------------------- #


def test_a_refusal_to_say_leaves_the_activity_pending_not_not_completed() -> None:
    graph = build_lifestyle_checkin([_MEAL])
    state = advance(
        start(graph, language=SupportedLanguage.ENGLISH),
        utterance="I'd rather not say",
        extractor=FakeSlotExtractor([Refused()]),
    ).state

    (obs,) = observe_lifestyle_checkin(state, activities=[_MEAL])

    assert obs.outcome is ActivityOutcome.PENDING
    assert obs.capture is CaptureState.REFUSED
    assert obs.detail is None


def test_reasks_exhausted_leaves_the_activity_pending_with_no_detail() -> None:
    graph = build_lifestyle_checkin(
        [
            ActivitySpec(
                activity_event_id="event-a",
                kind="meal",
                completion_prompt_key="lifestyle.meal.prompt",
                max_reasks=1,
            )
        ]
    )
    state = start(graph, language=SupportedLanguage.ENGLISH)
    state = advance(state, utterance="huh", extractor=FakeSlotExtractor([NotUnderstood()])).state
    state = advance(state, utterance="what", extractor=FakeSlotExtractor([NotUnderstood()])).state

    (obs,) = observe_lifestyle_checkin(state, activities=[_MEAL])

    assert obs.outcome is ActivityOutcome.PENDING
    assert obs.capture is CaptureState.NOT_CAPTURED
    assert obs.detail is None


def test_an_unreached_activity_is_pending() -> None:
    graph = build_lifestyle_checkin([_MEAL, _PHYSIO])
    state = start(graph, language=SupportedLanguage.ENGLISH)

    obs_a, obs_b = observe_lifestyle_checkin(state, activities=[_MEAL, _PHYSIO])

    assert obs_a.outcome is ActivityOutcome.PENDING
    assert obs_b.outcome is ActivityOutcome.PENDING


def test_a_persisted_value_turn_with_a_malformed_payload_is_not_trusted() -> None:
    # Only reachable from a hand-assembled history — activity_completion()'s
    # own validator would never produce this shape.
    graph = build_lifestyle_checkin([_MEAL])
    state = DialogueState(
        graph=graph,
        current_node_id=None,
        current_reask_count=0,
        history=(_value_turn(completion_node_id("event-a"), {"unexpected": "shape"}),),
        language=SupportedLanguage.ENGLISH,
    )

    (obs,) = observe_lifestyle_checkin(state, activities=[_MEAL])

    assert obs.outcome is ActivityOutcome.PENDING
    assert obs.capture is CaptureState.NOT_CAPTURED


def test_a_persisted_value_turn_with_a_non_mapping_payload_is_not_trusted() -> None:
    # Only reachable from a hand-assembled history — activity_completion()
    # itself always normalises a bare True into {"completed": True}, never
    # leaves it as a bare bool.
    graph = build_lifestyle_checkin([_MEAL])
    state = DialogueState(
        graph=graph,
        current_node_id=None,
        current_reask_count=0,
        history=(_value_turn(completion_node_id("event-a"), True),),
        language=SupportedLanguage.ENGLISH,
    )

    (obs,) = observe_lifestyle_checkin(state, activities=[_MEAL])

    assert obs.outcome is ActivityOutcome.PENDING
    assert obs.capture is CaptureState.NOT_CAPTURED


def test_hand_assembled_refused_and_not_captured_turns_map_correctly() -> None:
    graph = build_lifestyle_checkin([_MEAL, _PHYSIO])
    state = DialogueState(
        graph=graph,
        current_node_id=None,
        current_reask_count=0,
        history=(
            _refused_turn(completion_node_id("event-a")),
            _not_captured_turn(completion_node_id("event-b")),
        ),
        language=SupportedLanguage.ENGLISH,
    )

    obs_a, obs_b = observe_lifestyle_checkin(state, activities=[_MEAL, _PHYSIO])

    assert obs_a.capture is CaptureState.REFUSED
    assert obs_b.outcome is ActivityOutcome.PENDING
    assert obs_b.capture is CaptureState.NOT_CAPTURED


# --------------------------------------------------------------------------- #
# missed_lifestyle_checkin — a call that never reached the lifestyle section
# --------------------------------------------------------------------------- #


def test_a_missed_call_records_every_due_activity_pending() -> None:
    observations = missed_lifestyle_checkin([_MEAL, _PHYSIO])

    assert all(o.outcome is ActivityOutcome.PENDING for o in observations)
    assert all(o.detail is None for o in observations)
    assert all(o.capture is CaptureState.NOT_CAPTURED for o in observations)


def test_a_missed_call_with_no_due_activities_is_empty() -> None:
    assert missed_lifestyle_checkin([]) == ()
