"""The flow graph itself — nodes, and the next-node rule that links them.

CLAUDE.md: "the graph decides what to ask next, never the model." ``build_graph``
is the one place that decision gets made: a caller supplies the natural question
order as ``NodeSpec``s, each optionally tagged with the care-plan component it
belongs to, and only the specs whose component is activated survive — "only
activated care-plan components appear in the graph" is therefore a structural
property of the graph that gets built, not a runtime check ``advance()`` has to
remember to make. ``next_node_id`` is resolved once, here, from that surviving
order; nothing downstream ever recomputes or overrides it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from dialogue_engine.validators import SlotValidator


@dataclass(frozen=True)
class NodeSpec:
    """One question, as authored: no resolved routing yet."""

    id: str
    slot: str
    validator: SlotValidator
    #: A content-library key — never literal patient-facing text (CLAUDE.md:
    #: "Patient-facing text lives in the content library, never in Python string
    #: literals"). Resolving it to real words is a later phase's job.
    prompt_key: str
    #: A care-plan component kind (e.g. "medication", "vitals") this node belongs
    #: to, or None if it's always asked regardless of what's activated.
    component: str | None = None
    max_reasks: int = 2


@dataclass(frozen=True)
class Node:
    """A ``NodeSpec`` plus its resolved position in the built graph."""

    id: str
    slot: str
    validator: SlotValidator
    prompt_key: str
    max_reasks: int
    next_node_id: str | None


@dataclass(frozen=True)
class Graph:
    nodes: Mapping[str, Node]
    #: None only when the graph has no nodes at all (nothing activated, and no
    #: always-included specs were supplied).
    start_node_id: str | None


class GraphError(Exception):
    """Two ``NodeSpec``s were given the same id."""


def build_graph(specs: Sequence[NodeSpec], *, activated_components: frozenset[str]) -> Graph:
    included = [
        spec for spec in specs if spec.component is None or spec.component in activated_components
    ]

    seen: set[str] = set()
    for spec in included:
        if spec.id in seen:
            raise GraphError(f"duplicate node id {spec.id!r}")
        seen.add(spec.id)

    nodes: dict[str, Node] = {}
    for index, spec in enumerate(included):
        next_node_id = included[index + 1].id if index + 1 < len(included) else None
        nodes[spec.id] = Node(
            id=spec.id,
            slot=spec.slot,
            validator=spec.validator,
            prompt_key=spec.prompt_key,
            max_reasks=spec.max_reasks,
            next_node_id=next_node_id,
        )

    start_node_id = included[0].id if included else None
    return Graph(nodes=nodes, start_node_id=start_node_id)
