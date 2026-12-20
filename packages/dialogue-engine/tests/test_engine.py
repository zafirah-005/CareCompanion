from __future__ import annotations

import pytest

from dialogue_engine.engine import DialogueComplete, advance
from dialogue_engine.extraction import (
    ClinicalQuestionRaised,
    Extracted,
    FakeSlotExtractor,
    LanguageSwitchRequested,
    NotUnderstood,
    Refused,
)
from dialogue_engine.graph import NodeSpec, build_graph
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.state import CaptureState, resume, start
from dialogue_engine.validators import non_empty_text, numeric_range

_WELLBEING = NodeSpec(
    id="wellbeing", slot="wellbeing", validator=non_empty_text(), prompt_key="checkin.wellbeing"
)
_VITALS = NodeSpec(
    id="bp_systolic",
    slot="bp_systolic",
    validator=numeric_range(minimum=90, maximum=140),
    prompt_key="vitals.bp_systolic",
    component="vitals",
    max_reasks=1,
)
_APPOINTMENT = NodeSpec(
    id="appointment_confirm",
    slot="appointment_confirm",
    validator=non_empty_text(),
    prompt_key="appointment.confirm",
    component="appointments",
)

_GRAPH = build_graph(
    [_WELLBEING, _VITALS, _APPOINTMENT], activated_components=frozenset({"vitals", "appointments"})
)


def test_a_valid_extracted_value_is_captured_and_advances_to_the_next_node() -> None:
    state = start(_GRAPH, language=SupportedLanguage.ENGLISH)
    extractor = FakeSlotExtractor([Extracted(value="feeling okay")])

    result = advance(state, utterance="I'm feeling okay", extractor=extractor)

    assert result.record is not None
    assert result.record.capture == CaptureState.VALUE
    assert result.record.normalised_value == "feeling okay"
    assert result.record.terminal is True
    assert result.should_reask is False
    assert result.state.current_node_id == "bp_systolic"
    assert result.state.current_reask_count == 0


def test_a_refusal_is_recorded_and_advances_immediately_without_consuming_a_reask() -> None:
    state = start(_GRAPH, language=SupportedLanguage.ENGLISH)
    extractor = FakeSlotExtractor([Refused()])

    result = advance(state, utterance="I'd rather not say", extractor=extractor)

    assert result.record is not None
    assert result.record.capture == CaptureState.REFUSED
    assert result.record.normalised_value is None
    assert result.record.reask_count == 0
    assert result.state.current_node_id == "bp_systolic"


def test_not_understood_under_the_reask_limit_stays_on_the_same_node() -> None:
    state = start(_GRAPH, language=SupportedLanguage.ENGLISH)
    extractor = FakeSlotExtractor([NotUnderstood()])

    result = advance(state, utterance="mumble mumble", extractor=extractor)

    assert result.record is not None
    assert result.record.capture == CaptureState.NOT_CAPTURED
    assert result.record.terminal is False
    assert result.should_reask is True
    assert result.state.current_node_id == "wellbeing"
    assert result.state.current_reask_count == 1


def test_a_value_that_fails_validation_follows_the_same_reask_path_as_not_understood() -> None:
    state = start(_GRAPH, language=SupportedLanguage.ENGLISH)
    # bp_systolic isn't the current node yet; walk there first.
    state = advance(
        state, utterance="fine", extractor=FakeSlotExtractor([Extracted(value="fine")])
    ).state
    assert state.current_node_id == "bp_systolic"

    result = advance(
        state, utterance="two hundred", extractor=FakeSlotExtractor([Extracted(value=200)])
    )

    assert result.record is not None
    assert result.record.capture == CaptureState.NOT_CAPTURED
    assert result.should_reask is True
    assert result.state.current_node_id == "bp_systolic"


def test_reasks_exhausted_records_not_captured_and_advances() -> None:
    # _VITALS has max_reasks=1: one retry allowed, then give up.
    state = start(_GRAPH, language=SupportedLanguage.ENGLISH)
    state = advance(
        state, utterance="fine", extractor=FakeSlotExtractor([Extracted(value="fine")])
    ).state
    state = advance(state, utterance="huh", extractor=FakeSlotExtractor([NotUnderstood()])).state
    assert state.current_node_id == "bp_systolic"
    assert state.current_reask_count == 1

    result = advance(
        state, utterance="still confused", extractor=FakeSlotExtractor([NotUnderstood()])
    )

    assert result.record is not None
    assert result.record.capture == CaptureState.NOT_CAPTURED
    assert result.record.terminal is True
    assert result.record.reask_count == 2
    assert result.should_reask is False
    assert result.state.current_node_id == "appointment_confirm"
    assert result.state.current_reask_count == 0


def test_advance_on_a_completed_dialogue_raises() -> None:
    single_node_graph = build_graph([_WELLBEING], activated_components=frozenset())
    state = advance(
        start(single_node_graph, language=SupportedLanguage.ENGLISH),
        utterance="fine",
        extractor=FakeSlotExtractor([Extracted(value="fine")]),
    ).state
    assert state.current_node_id is None

    with pytest.raises(DialogueComplete):
        advance(state, utterance="anything", extractor=FakeSlotExtractor([]))


def test_a_full_happy_path_walkthrough_completes_every_node_in_order() -> None:
    state = start(_GRAPH, language=SupportedLanguage.ENGLISH)
    extractor = FakeSlotExtractor(
        [Extracted(value="feeling okay"), Extracted(value=120), Extracted(value="confirmed")]
    )

    for utterance in ("feeling okay", "one twenty", "confirmed"):
        result = advance(state, utterance=utterance, extractor=extractor)
        state = result.state

    assert state.current_node_id is None
    assert [record.node_id for record in state.history] == [
        "wellbeing",
        "bp_systolic",
        "appointment_confirm",
    ]
    assert all(record.capture == CaptureState.VALUE for record in state.history)
    assert extractor.calls == [
        ("feeling okay", "wellbeing", SupportedLanguage.ENGLISH),
        ("one twenty", "bp_systolic", SupportedLanguage.ENGLISH),
        ("confirmed", "appointment_confirm", SupportedLanguage.ENGLISH),
    ]


def test_resume_round_trip_continues_exactly_where_a_dropped_call_left_off() -> None:
    # First "call": answer the first node, then the connection drops mid re-ask
    # on the second.
    state = start(_GRAPH, language=SupportedLanguage.ENGLISH)
    state = advance(
        state,
        utterance="feeling okay",
        extractor=FakeSlotExtractor([Extracted(value="feeling okay")]),
    ).state
    state = advance(state, utterance="what?", extractor=FakeSlotExtractor([NotUnderstood()])).state
    assert state.current_node_id == "bp_systolic"
    assert state.current_reask_count == 1
    dropped_history = state.history

    # New call attempt: rehydrate from exactly what was persisted.
    resumed = resume(_GRAPH, dropped_history, language=SupportedLanguage.ENGLISH)

    assert resumed.current_node_id == "bp_systolic"
    assert resumed.current_reask_count == 0  # fresh re-ask budget, per CM-05
    assert resumed.history == dropped_history

    # Finish the conversation from here.
    resumed = advance(
        resumed, utterance="one twenty", extractor=FakeSlotExtractor([Extracted(value=120)])
    ).state
    resumed = advance(
        resumed, utterance="confirmed", extractor=FakeSlotExtractor([Extracted(value="confirmed")])
    ).state

    assert resumed.current_node_id is None
    assert [record.node_id for record in resumed.history] == [
        "wellbeing",
        "bp_systolic",  # the interrupted re-ask attempt, preserved
        "bp_systolic",  # the successful retry after resuming
        "appointment_confirm",
    ]


# --------------------------------------------------------------------------- #
# language switching mid-call (CV-11)
# --------------------------------------------------------------------------- #


def test_language_switch_requested_updates_language_without_advancing_or_consuming_a_reask() -> (
    None
):
    state = start(_GRAPH, language=SupportedLanguage.ENGLISH)

    result = advance(
        state,
        utterance="hindi madhe bola",
        extractor=FakeSlotExtractor([LanguageSwitchRequested(language=SupportedLanguage.HINDI)]),
    )

    assert result.record is None
    assert result.should_reask is True
    assert result.language_switch is not None
    assert result.language_switch.previous is SupportedLanguage.ENGLISH
    assert result.language_switch.new is SupportedLanguage.HINDI
    assert result.state.language is SupportedLanguage.HINDI
    assert result.state.current_node_id == "wellbeing"
    assert result.state.current_reask_count == 0


def test_language_switch_leaves_history_and_reask_count_untouched() -> None:
    state = start(_GRAPH, language=SupportedLanguage.ENGLISH)
    state = advance(state, utterance="huh", extractor=FakeSlotExtractor([NotUnderstood()])).state
    assert state.current_reask_count == 1
    history_before = state.history

    result = advance(
        state,
        utterance="speak marathi please",
        extractor=FakeSlotExtractor([LanguageSwitchRequested(language=SupportedLanguage.MARATHI)]),
    )

    assert result.state.history == history_before
    assert result.state.current_reask_count == 1
    assert result.state.current_node_id == "wellbeing"


def test_a_normal_answer_after_a_switch_is_extracted_in_the_new_language() -> None:
    state = start(_GRAPH, language=SupportedLanguage.ENGLISH)
    state = advance(
        state,
        utterance="switch to hindi",
        extractor=FakeSlotExtractor([LanguageSwitchRequested(language=SupportedLanguage.HINDI)]),
    ).state

    extractor = FakeSlotExtractor([Extracted(value="theek hoon")])
    advance(state, utterance="theek hoon", extractor=extractor)

    assert extractor.calls == [("theek hoon", "wellbeing", SupportedLanguage.HINDI)]


def test_switching_to_the_same_language_is_still_recorded() -> None:
    state = start(_GRAPH, language=SupportedLanguage.ENGLISH)

    result = advance(
        state,
        utterance="let's continue in english",
        extractor=FakeSlotExtractor([LanguageSwitchRequested(language=SupportedLanguage.ENGLISH)]),
    )

    assert result.language_switch is not None
    assert result.language_switch.previous is SupportedLanguage.ENGLISH
    assert result.language_switch.new is SupportedLanguage.ENGLISH
    assert result.state.language is SupportedLanguage.ENGLISH


# --------------------------------------------------------------------------- #
# clinical questions never reach the model (MD-07)
# --------------------------------------------------------------------------- #


def test_clinical_question_raised_reasks_the_same_node_without_consuming_a_reask_md07() -> None:
    state = start(_GRAPH, language=SupportedLanguage.ENGLISH)

    result = advance(
        state,
        utterance="how many tablets should I take?",
        extractor=FakeSlotExtractor(
            [ClinicalQuestionRaised(question_verbatim="how many tablets should I take?")]
        ),
    )

    assert result.record is None
    assert result.should_reask is True
    assert result.clinical_question is not None
    assert result.clinical_question.question_verbatim == "how many tablets should I take?"
    assert result.state.current_node_id == "wellbeing"
    assert result.state.current_reask_count == 0


def test_clinical_question_raised_leaves_history_and_state_byte_identical_md07() -> None:
    # The strongest possible "touches nothing" proof: advance() hands back the
    # very same state object, not merely an equal one — a clinical question
    # changes nothing about dialogue progress at all, unlike a language switch
    # (which at least changes `language`).
    state = start(_GRAPH, language=SupportedLanguage.ENGLISH)
    state = advance(state, utterance="huh", extractor=FakeSlotExtractor([NotUnderstood()])).state
    assert state.current_reask_count == 1

    result = advance(
        state,
        utterance="is this normal?",
        extractor=FakeSlotExtractor([ClinicalQuestionRaised(question_verbatim="is this normal?")]),
    )

    assert result.state is state


def test_a_normal_answer_after_a_clinical_question_is_still_extracted_normally_md07() -> None:
    state = start(_GRAPH, language=SupportedLanguage.ENGLISH)
    state = advance(
        state,
        utterance="what's this medicine for?",
        extractor=FakeSlotExtractor(
            [ClinicalQuestionRaised(question_verbatim="what's this medicine for?")]
        ),
    ).state

    result = advance(
        state,
        utterance="feeling okay",
        extractor=FakeSlotExtractor([Extracted(value="feeling okay")]),
    )

    assert result.record is not None
    assert result.record.capture == CaptureState.VALUE
    assert result.state.current_node_id == "bp_systolic"
