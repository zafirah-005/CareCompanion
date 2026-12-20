from __future__ import annotations

import pytest

from dialogue_engine.graph import GraphError, NodeSpec, build_graph
from dialogue_engine.validators import non_empty_text

_WELLBEING = NodeSpec(
    id="wellbeing", slot="wellbeing", validator=non_empty_text(), prompt_key="checkin.wellbeing"
)
_MEDICATION = NodeSpec(
    id="medication_taken",
    slot="medication_taken",
    validator=non_empty_text(),
    prompt_key="medication.taken",
    component="medication",
)
_HYDRATION = NodeSpec(
    id="hydration_amount",
    slot="hydration_amount",
    validator=non_empty_text(),
    prompt_key="hydration.amount",
    component="hydration",
)


def test_a_node_with_no_component_is_always_included() -> None:
    graph = build_graph([_WELLBEING], activated_components=frozenset())

    assert set(graph.nodes) == {"wellbeing"}
    assert graph.start_node_id == "wellbeing"


def test_only_activated_components_survive() -> None:
    graph = build_graph(
        [_WELLBEING, _MEDICATION, _HYDRATION], activated_components=frozenset({"medication"})
    )

    assert set(graph.nodes) == {"wellbeing", "medication_taken"}


def test_every_activated_component_survives() -> None:
    graph = build_graph(
        [_WELLBEING, _MEDICATION, _HYDRATION],
        activated_components=frozenset({"medication", "hydration"}),
    )

    assert set(graph.nodes) == {"wellbeing", "medication_taken", "hydration_amount"}


def test_nodes_are_linked_in_the_supplied_order_skipping_filtered_ones() -> None:
    graph = build_graph(
        [_WELLBEING, _MEDICATION, _HYDRATION], activated_components=frozenset({"hydration"})
    )

    assert graph.nodes["wellbeing"].next_node_id == "hydration_amount"
    assert graph.nodes["hydration_amount"].next_node_id is None


def test_the_last_node_has_no_next_node() -> None:
    graph = build_graph([_WELLBEING, _MEDICATION], activated_components=frozenset({"medication"}))

    assert graph.nodes["medication_taken"].next_node_id is None


def test_nothing_activated_and_no_always_on_nodes_is_an_empty_graph() -> None:
    graph = build_graph([_MEDICATION, _HYDRATION], activated_components=frozenset())

    assert graph.nodes == {}
    assert graph.start_node_id is None


def test_a_duplicate_node_id_is_a_graph_error() -> None:
    duplicate = NodeSpec(
        id="wellbeing", slot="other", validator=non_empty_text(), prompt_key="checkin.other"
    )

    with pytest.raises(GraphError, match="wellbeing"):
        build_graph([_WELLBEING, duplicate], activated_components=frozenset())


def test_node_carries_through_its_slot_and_prompt_key() -> None:
    graph = build_graph([_WELLBEING], activated_components=frozenset())

    node = graph.nodes["wellbeing"]
    assert node.slot == "wellbeing"
    assert node.prompt_key == "checkin.wellbeing"
    assert node.max_reasks == 2
