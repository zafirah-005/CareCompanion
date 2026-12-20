"""The slot store: what's been captured so far, and where the dialogue is now.

``DialogueState`` is immutable — every transition (see ``engine.advance``)
returns a new one. ``resume`` is what makes a dropped call resume from the last
completed node (CM-05) rather than restarting: given the graph and whatever
``SlotRecord``s were already persisted (e.g. reconstructed from ``call_turns``
rows), it positions at the first node with no *terminal* record. A node whose
last attempt was a re-ask-in-progress is not skipped — the call resumes there,
with a fresh re-ask budget; CM-05 only promises resuming from the last
*completed* node, not recovering exactly which re-ask attempt was interrupted.
"""

from __future__ import annotations

import enum
from collections.abc import Sequence
from dataclasses import dataclass

from dialogue_engine.graph import Graph
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.validators import SlotValue


class CaptureState(enum.StrEnum):
    """Mirrors care_api.db.enums.CaptureState's values exactly (by value, not by
    import — see the plan's dependency note) so persisting a SlotRecord's capture
    into ``call_turns.capture`` is a trivial 1:1, with no coupling to care-api.
    """

    VALUE = "value"
    REFUSED = "refused"
    NOT_CAPTURED = "not_captured"


@dataclass(frozen=True)
class SlotRecord:
    """One turn's outcome — one ``call_turns`` row, in the caller's persistence
    layer. A re-ask writes a new record with the same ``node_id``, matching
    ``call_turns`` being one row per turn, not per node."""

    node_id: str
    slot: str
    raw_utterance: str | None
    normalised_value: SlotValue
    capture: CaptureState
    reask_count: int
    #: False: an in-progress re-ask, this node is still open. True: this node is
    #: now closed (a value/refusal was captured, or re-asks were exhausted).
    terminal: bool


@dataclass(frozen=True)
class DialogueState:
    graph: Graph
    current_node_id: str | None
    #: Re-asks attempted so far for *current_node_id only* — resets to 0 whenever
    #: the current node changes, including on resume().
    current_reask_count: int
    #: Every turn so far, in order, including re-ask attempts.
    history: tuple[SlotRecord, ...]
    #: The language this call is presently being conducted in. Required, no
    #: default: like every other patient fact in this codebase (e.g.
    #: ``Patient.preferred_language`` is ``NOT NULL``), the caller must supply a
    #: real value — defaulting to English here would be exactly the kind of
    #: guess CLAUDE.md prohibits, applied to a patient fact (CV-10).
    language: SupportedLanguage


def start(graph: Graph, *, language: SupportedLanguage) -> DialogueState:
    return DialogueState(
        graph=graph,
        current_node_id=graph.start_node_id,
        current_reask_count=0,
        history=(),
        language=language,
    )


def resume(
    graph: Graph, history: Sequence[SlotRecord], *, language: SupportedLanguage
) -> DialogueState:
    terminal_node_ids = {record.node_id for record in history if record.terminal}

    current = graph.start_node_id
    while current is not None and current in terminal_node_ids:
        current = graph.nodes[current].next_node_id

    return DialogueState(
        graph=graph,
        current_node_id=current,
        current_reask_count=0,
        history=tuple(history),
        language=language,
    )
