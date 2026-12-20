from __future__ import annotations

from dialogue_engine.graph import NodeSpec, build_graph
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.state import CaptureState, SlotRecord, resume, start
from dialogue_engine.validators import non_empty_text

_SPECS = [
    NodeSpec(id="a", slot="a", validator=non_empty_text(), prompt_key="k.a"),
    NodeSpec(id="b", slot="b", validator=non_empty_text(), prompt_key="k.b"),
    NodeSpec(id="c", slot="c", validator=non_empty_text(), prompt_key="k.c"),
]
_GRAPH = build_graph(_SPECS, activated_components=frozenset())


def _terminal_record(node_id: str) -> SlotRecord:
    return SlotRecord(
        node_id=node_id,
        slot=node_id,
        raw_utterance="something",
        normalised_value="something",
        capture=CaptureState.VALUE,
        reask_count=0,
        terminal=True,
    )


def _in_progress_record(node_id: str) -> SlotRecord:
    return SlotRecord(
        node_id=node_id,
        slot=node_id,
        raw_utterance="huh?",
        normalised_value=None,
        capture=CaptureState.NOT_CAPTURED,
        reask_count=1,
        terminal=False,
    )


def test_start_begins_at_the_graphs_start_node_with_no_history() -> None:
    state = start(_GRAPH, language=SupportedLanguage.ENGLISH)

    assert state.current_node_id == "a"
    assert state.current_reask_count == 0
    assert state.history == ()


def test_start_on_an_empty_graph_has_no_current_node() -> None:
    empty_graph = build_graph([], activated_components=frozenset())

    assert start(empty_graph, language=SupportedLanguage.ENGLISH).current_node_id is None


def test_resume_with_no_history_starts_at_the_beginning() -> None:
    state = resume(_GRAPH, [], language=SupportedLanguage.ENGLISH)

    assert state.current_node_id == "a"


def test_resume_skips_nodes_with_a_terminal_record() -> None:
    state = resume(_GRAPH, [_terminal_record("a")], language=SupportedLanguage.ENGLISH)

    assert state.current_node_id == "b"


def test_resume_skips_multiple_completed_nodes() -> None:
    state = resume(
        _GRAPH, [_terminal_record("a"), _terminal_record("b")], language=SupportedLanguage.ENGLISH
    )

    assert state.current_node_id == "c"


def test_resume_does_not_skip_a_node_whose_last_attempt_was_only_an_in_progress_reask() -> None:
    state = resume(_GRAPH, [_in_progress_record("a")], language=SupportedLanguage.ENGLISH)

    assert state.current_node_id == "a"


def test_resume_resets_the_reask_count_even_if_history_shows_reasks() -> None:
    state = resume(
        _GRAPH,
        [_in_progress_record("a"), _in_progress_record("a")],
        language=SupportedLanguage.ENGLISH,
    )

    assert state.current_node_id == "a"
    assert state.current_reask_count == 0


def test_resume_when_every_node_is_terminal_has_no_current_node() -> None:
    state = resume(
        _GRAPH,
        [_terminal_record("a"), _terminal_record("b"), _terminal_record("c")],
        language=SupportedLanguage.ENGLISH,
    )

    assert state.current_node_id is None


def test_resume_preserves_the_full_history_it_was_given() -> None:
    history = [_terminal_record("a"), _in_progress_record("b")]

    state = resume(_GRAPH, history, language=SupportedLanguage.ENGLISH)

    assert state.history == tuple(history)


def test_start_sets_the_given_language() -> None:
    state = start(_GRAPH, language=SupportedLanguage.MARATHI)

    assert state.language is SupportedLanguage.MARATHI


def test_resume_preserves_the_given_language() -> None:
    state = resume(_GRAPH, [_terminal_record("a")], language=SupportedLanguage.HINDI)

    assert state.language is SupportedLanguage.HINDI
