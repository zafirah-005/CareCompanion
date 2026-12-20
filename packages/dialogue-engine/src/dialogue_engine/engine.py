"""The step functions: one patient input in, one turn outcome out.

``advance`` takes an utterance; ``advance_language_key`` a keypad press on the
language handshake (CV-10); ``advance_no_input`` a silence timeout.

This is the only place the four CLAUDE.md hard requirements actually execute:
the extractor's output can only ever fill or fail a slot, never choose the next
node (``node.next_node_id`` was fixed at ``build_graph`` time); a validation
failure or an unintelligible answer is re-asked up to ``node.max_reasks`` times
and then recorded ``NOT_CAPTURED`` — there is no third path that invents a value.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from dialogue_engine.extraction import (
    ClinicalQuestionRaised,
    Extracted,
    LanguageSwitchRequested,
    Refused,
    SlotExtractor,
)
from dialogue_engine.graph import Node
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.state import CaptureState, DialogueState, SlotRecord
from dialogue_engine.validators import ValidationOk


class DialogueComplete(Exception):
    """``advance()`` was called with no current node — the graph already finished."""


@dataclass(frozen=True)
class LanguageSwitch:
    """Describes a language-switch turn, for a caller that wants to react to it
    (e.g. play an acknowledgement, or persist the new default — CV-12)."""

    previous: SupportedLanguage
    new: SupportedLanguage


@dataclass(frozen=True)
class AdvanceResult:
    state: DialogueState
    #: None only on a language-switch turn (CV-11) — the patient didn't answer
    #: the current node, they changed language, so there is no slot outcome to
    #: record for this turn.
    record: SlotRecord | None
    #: True: ask the SAME node's prompt again. False: state.current_node_id says
    #: what to ask next — or None, meaning the dialogue is complete.
    should_reask: bool
    #: Non-None only on a language-switch turn.
    language_switch: LanguageSwitch | None = None
    #: Non-None only on a turn where the patient raised a clinical question
    #: instead of answering (MD-07).
    clinical_question: ClinicalQuestionRaised | None = None


def advance(state: DialogueState, *, utterance: str, extractor: SlotExtractor) -> AdvanceResult:
    node = _current_node(state)

    result = extractor.extract(utterance=utterance, node=node, language=state.language)

    if isinstance(result, LanguageSwitchRequested):
        return _switch_language(state, result.language)

    if isinstance(result, ClinicalQuestionRaised):
        return _raise_clinical_question(state, result)

    if isinstance(result, Refused):
        record = SlotRecord(
            node_id=node.id,
            slot=node.slot,
            raw_utterance=utterance,
            normalised_value=None,
            capture=CaptureState.REFUSED,
            reask_count=state.current_reask_count,
            terminal=True,
        )
        return _advance_to_next(state, node, record)

    if isinstance(result, Extracted):
        validation = node.validator(result.value)
        if isinstance(validation, ValidationOk):
            record = SlotRecord(
                node_id=node.id,
                slot=node.slot,
                raw_utterance=utterance,
                normalised_value=validation.normalised_value,
                capture=CaptureState.VALUE,
                reask_count=state.current_reask_count,
                terminal=True,
            )
            return _advance_to_next(state, node, record)
        # else: validation failed — falls through to the re-ask policy below,
        # identically to a NotUnderstood extraction.

    return _reask_or_give_up(state, node, utterance)


def advance_language_key(
    state: DialogueState, *, key: str, keymap: Mapping[str, SupportedLanguage]
) -> AdvanceResult:
    """CV-10: a keypad press on a yes/no language-confirm node (the language
    handshake), alongside — never instead of — the spoken answer ``advance``
    handles.

    No extractor on this path at all: a keypad digit is an exact, closed input,
    so there is nothing for Layer 1 to interpret. A mapped key both sets the
    call's language (the same single source of truth a spoken switch uses,
    ``DialogueState.language``) and confirms it, settling the node as a normal
    yes/no ``VALUE``; ``raw_utterance`` records what was actually pressed
    (``"dtmf:2"``). An unmapped key is not a guess at the nearest language —
    it goes through the same re-ask policy as an unintelligible answer.
    """
    node = _current_node(state)
    raw_input = f"dtmf:{key}"

    language = keymap.get(key)
    if language is None:
        return _reask_or_give_up(state, node, raw_input)

    validation = node.validator(True)
    if not isinstance(validation, ValidationOk):
        raise ValueError(
            f"advance_language_key needs a yes/no confirm node; {node.id!r} rejected a confirmation"
        )
    record = SlotRecord(
        node_id=node.id,
        slot=node.slot,
        raw_utterance=raw_input,
        normalised_value=validation.normalised_value,
        capture=CaptureState.VALUE,
        reask_count=state.current_reask_count,
        terminal=True,
    )
    result = _advance_to_next(replace(state, language=language), node, record)
    if language is state.language:
        return result
    return replace(result, language_switch=LanguageSwitch(previous=state.language, new=language))


def advance_no_input(state: DialogueState) -> AdvanceResult:
    """The patient neither spoke nor pressed a key before the caller's
    silence timeout. Silence is not an answer: the same re-ask policy as an
    unintelligible reply, ending in ``NOT_CAPTURED`` — never a default value.
    The timeout itself is the caller's (this package has no clock)."""
    return _reask_or_give_up(state, _current_node(state), None)


def _current_node(state: DialogueState) -> Node:
    if state.current_node_id is None:
        raise DialogueComplete("the dialogue has no more nodes to ask")
    return state.graph.nodes[state.current_node_id]


def _reask_or_give_up(state: DialogueState, node: Node, utterance: str | None) -> AdvanceResult:
    next_reask_count = state.current_reask_count + 1

    if next_reask_count <= node.max_reasks:
        record = SlotRecord(
            node_id=node.id,
            slot=node.slot,
            raw_utterance=utterance,
            normalised_value=None,
            capture=CaptureState.NOT_CAPTURED,
            reask_count=next_reask_count,
            terminal=False,
        )
        new_state = replace(
            state, current_reask_count=next_reask_count, history=(*state.history, record)
        )
        return AdvanceResult(state=new_state, record=record, should_reask=True)

    record = SlotRecord(
        node_id=node.id,
        slot=node.slot,
        raw_utterance=utterance,
        normalised_value=None,
        capture=CaptureState.NOT_CAPTURED,
        reask_count=next_reask_count,
        terminal=True,
    )
    return _advance_to_next(state, node, record)


def _switch_language(state: DialogueState, language: SupportedLanguage) -> AdvanceResult:
    """CV-11: touches only ``language`` — ``current_node_id``,
    ``current_reask_count`` and ``history`` are byte-for-byte unchanged, so the
    same node is re-asked next turn (in the new language) with an untouched
    re-ask budget. This never counts as a failure to understand the *question*.
    A same-language "switch" is not special-cased; the caller may skip
    persisting it as a new default (CV-12) if it turns out to be a no-op."""
    switch = LanguageSwitch(previous=state.language, new=language)
    new_state = replace(state, language=language)
    return AdvanceResult(state=new_state, record=None, should_reask=True, language_switch=switch)


def _raise_clinical_question(state: DialogueState, raised: ClinicalQuestionRaised) -> AdvanceResult:
    """MD-07: the pure, structural proof this path never reaches the model —
    it returns the SAME ``state`` object unchanged (not even ``replace()``),
    since raising a clinical question changes nothing about dialogue
    progress. More conservative than ``_switch_language``, which at least
    changes ``language``: here nothing changes at all."""
    return AdvanceResult(state=state, record=None, should_reask=True, clinical_question=raised)


def _advance_to_next(state: DialogueState, node: Node, record: SlotRecord) -> AdvanceResult:
    new_state = replace(
        state,
        current_node_id=node.next_node_id,
        current_reask_count=0,
        history=(*state.history, record),
    )
    return AdvanceResult(state=new_state, record=record, should_reask=False)
