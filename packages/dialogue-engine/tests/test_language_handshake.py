from __future__ import annotations

import pytest

from dialogue_engine.engine import (
    DialogueComplete,
    advance,
    advance_language_key,
    advance_no_input,
)
from dialogue_engine.extraction import Extracted, FakeSlotExtractor, LanguageSwitchRequested
from dialogue_engine.graph import NodeSpec, build_graph
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.language_handshake import (
    LANGUAGE_HANDSHAKE_NODE_ID,
    LANGUAGE_MENU,
    LANGUAGE_MENU_KEYS,
    build_language_handshake,
)
from dialogue_engine.state import CaptureState, start
from dialogue_engine.validators import integer_range


def test_the_handshake_graph_has_exactly_one_node_using_its_prompt_key() -> None:
    graph = build_language_handshake()

    assert set(graph.nodes) == {LANGUAGE_HANDSHAKE_NODE_ID}
    assert graph.nodes[LANGUAGE_HANDSHAKE_NODE_ID].prompt_key == "language_handshake.confirm"
    assert graph.nodes[LANGUAGE_HANDSHAKE_NODE_ID].next_node_id is None


def test_a_custom_prompt_key_and_reask_budget_are_honoured() -> None:
    graph = build_language_handshake(prompt_key="custom.key", max_reasks=5)

    node = graph.nodes[LANGUAGE_HANDSHAKE_NODE_ID]
    assert node.prompt_key == "custom.key"
    assert node.max_reasks == 5


def test_confirming_yes_settles_the_node_and_completes_the_handshake() -> None:
    graph = build_language_handshake()
    state = start(graph, language=SupportedLanguage.MARATHI)

    result = advance(state, utterance="yes", extractor=FakeSlotExtractor([Extracted(value=True)]))

    assert result.record is not None
    assert result.record.capture == CaptureState.VALUE
    assert result.record.terminal is True
    assert result.state.current_node_id is None
    assert result.state.language is SupportedLanguage.MARATHI


def test_naming_a_different_language_is_handled_identically_to_a_mid_call_switch() -> None:
    graph = build_language_handshake()
    state = start(graph, language=SupportedLanguage.ENGLISH)

    result = advance(
        state,
        utterance="marathi madhe bola",
        extractor=FakeSlotExtractor([LanguageSwitchRequested(language=SupportedLanguage.MARATHI)]),
    )

    assert result.record is None
    assert result.should_reask is True
    assert result.language_switch is not None
    assert result.language_switch.new is SupportedLanguage.MARATHI
    # The same node is re-presented, now in the new language.
    assert result.state.current_node_id == LANGUAGE_HANDSHAKE_NODE_ID
    assert result.state.language is SupportedLanguage.MARATHI


# --------------------------------------------------------------------------- #
# CV-10: the keypad menu, alongside the spoken answer
# --------------------------------------------------------------------------- #


def test_cv10_the_keypad_menu_offers_each_supported_language_exactly_once() -> None:
    assert [key for key, _ in LANGUAGE_MENU] == ["1", "2", "3"]
    assert sorted(language for _, language in LANGUAGE_MENU) == sorted(SupportedLanguage)
    assert dict(LANGUAGE_MENU) == dict(LANGUAGE_MENU_KEYS)


def test_cv10_the_keypad_map_is_read_only() -> None:
    with pytest.raises(TypeError):
        LANGUAGE_MENU_KEYS["9"] = SupportedLanguage.ENGLISH  # type: ignore[index]


@pytest.mark.parametrize(
    ("key", "language"),
    [
        ("1", SupportedLanguage.HINDI),
        ("2", SupportedLanguage.MARATHI),
        ("3", SupportedLanguage.ENGLISH),
    ],
)
def test_cv10_a_menu_key_sets_the_language_and_settles_the_handshake(
    key: str, language: SupportedLanguage
) -> None:
    state = start(build_language_handshake(), language=SupportedLanguage.ENGLISH)

    result = advance_language_key(state, key=key, keymap=LANGUAGE_MENU_KEYS)

    assert result.state.language is language
    assert result.state.current_node_id is None  # handshake complete
    assert result.should_reask is False
    assert result.record is not None
    assert result.record.node_id == LANGUAGE_HANDSHAKE_NODE_ID
    assert result.record.capture == CaptureState.VALUE
    assert result.record.normalised_value is True
    assert result.record.raw_utterance == f"dtmf:{key}"
    assert result.record.terminal is True


def test_cv10_a_key_for_a_different_language_reports_the_switch() -> None:
    state = start(build_language_handshake(), language=SupportedLanguage.ENGLISH)

    result = advance_language_key(state, key="2", keymap=LANGUAGE_MENU_KEYS)

    assert result.language_switch is not None
    assert result.language_switch.previous is SupportedLanguage.ENGLISH
    assert result.language_switch.new is SupportedLanguage.MARATHI


def test_cv10_a_key_for_the_language_on_file_confirms_without_a_switch() -> None:
    state = start(build_language_handshake(), language=SupportedLanguage.MARATHI)

    result = advance_language_key(state, key="2", keymap=LANGUAGE_MENU_KEYS)

    assert result.language_switch is None
    assert result.state.language is SupportedLanguage.MARATHI
    assert result.state.current_node_id is None


@pytest.mark.parametrize("key", ["0", "4", "9", "*", "#"])
def test_cv10_an_unmapped_key_is_reasked_never_guessed(key: str) -> None:
    state = start(build_language_handshake(), language=SupportedLanguage.MARATHI)

    result = advance_language_key(state, key=key, keymap=LANGUAGE_MENU_KEYS)

    assert result.should_reask is True
    assert result.language_switch is None
    assert result.state.language is SupportedLanguage.MARATHI  # untouched
    assert result.state.current_node_id == LANGUAGE_HANDSHAKE_NODE_ID
    assert result.record is not None
    assert result.record.capture == CaptureState.NOT_CAPTURED
    assert result.record.raw_utterance == f"dtmf:{key}"
    assert result.record.terminal is False


def test_cv10_unmapped_keys_exhaust_the_reask_budget_and_keep_the_language_on_file() -> None:
    state = start(build_language_handshake(max_reasks=1), language=SupportedLanguage.HINDI)

    first = advance_language_key(state, key="9", keymap=LANGUAGE_MENU_KEYS)
    second = advance_language_key(first.state, key="#", keymap=LANGUAGE_MENU_KEYS)

    assert second.should_reask is False
    assert second.state.current_node_id is None
    assert second.record is not None
    assert second.record.capture == CaptureState.NOT_CAPTURED
    assert second.record.terminal is True
    # The on-file preferred language (onboarding's record), not a guess.
    assert second.state.language is SupportedLanguage.HINDI


def test_cv10_voice_and_keypad_mix_in_one_handshake() -> None:
    """Say "hindi" (a spoken switch re-presents the node), then press 2."""
    state = start(build_language_handshake(), language=SupportedLanguage.ENGLISH)
    spoken = advance(
        state,
        utterance="hindi",
        extractor=FakeSlotExtractor([LanguageSwitchRequested(language=SupportedLanguage.HINDI)]),
    )

    pressed = advance_language_key(spoken.state, key="2", keymap=LANGUAGE_MENU_KEYS)

    assert pressed.state.language is SupportedLanguage.MARATHI
    assert pressed.language_switch is not None
    assert pressed.language_switch.previous is SupportedLanguage.HINDI
    assert pressed.state.current_node_id is None


def test_cv10_a_keypress_after_the_handshake_is_complete_raises() -> None:
    state = start(build_language_handshake(), language=SupportedLanguage.ENGLISH)
    done = advance_language_key(state, key="3", keymap=LANGUAGE_MENU_KEYS).state

    with pytest.raises(DialogueComplete):
        advance_language_key(done, key="1", keymap=LANGUAGE_MENU_KEYS)


def test_cv10_a_language_key_is_refused_on_a_node_that_isnt_a_yes_no_confirm() -> None:
    """A keypad press can never become, say, a pain score."""
    graph = build_graph(
        [
            NodeSpec(
                id="symptom.pain.severity",
                slot="pain",
                validator=integer_range(minimum=0, maximum=10),
                prompt_key="symptom.pain.severity_0_10",
            )
        ],
        activated_components=frozenset(),
    )
    state = start(graph, language=SupportedLanguage.ENGLISH)

    with pytest.raises(ValueError, match="yes/no confirm node"):
        advance_language_key(state, key="1", keymap=LANGUAGE_MENU_KEYS)


# --------------------------------------------------------------------------- #
# No input at all
# --------------------------------------------------------------------------- #


def test_cv10_silence_is_reasked_then_recorded_not_captured() -> None:
    state = start(build_language_handshake(max_reasks=1), language=SupportedLanguage.MARATHI)

    first = advance_no_input(state)
    assert first.should_reask is True
    assert first.record is not None
    assert first.record.raw_utterance is None
    assert first.record.capture == CaptureState.NOT_CAPTURED
    assert first.record.terminal is False

    second = advance_no_input(first.state)
    assert second.should_reask is False
    assert second.record is not None
    assert second.record.terminal is True
    assert second.record.capture == CaptureState.NOT_CAPTURED
    assert second.state.current_node_id is None
    assert second.state.language is SupportedLanguage.MARATHI


def test_no_input_on_a_complete_dialogue_raises() -> None:
    state = start(build_language_handshake(max_reasks=0), language=SupportedLanguage.ENGLISH)
    done = advance_no_input(state).state
    assert done.current_node_id is None

    with pytest.raises(DialogueComplete):
        advance_no_input(done)
