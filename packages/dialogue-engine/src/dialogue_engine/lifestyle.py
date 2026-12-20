"""Meal, hydration, activity and physiotherapy completion (LS-01..07).

Unlike vitals, one turn is enough here — there is no numeric value needing a
read-back, just "did you do it" plus, for LS-05, an optional pain/difficulty
detail or a stated reason it wasn't done. So this module mirrors
``medication.py``'s shape exactly: one node per activity, its answer collapsed
into a single multi-shape validator (:func:`dialogue_engine.validators.activity_completion`).

This module only *builds* a lifestyle-checkin graph out of the primitives in
``graph.py`` and *reads back* what it captured — same doctrine as
``checkin.py`` and ``medication.py``.
"""

from __future__ import annotations

import enum
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from dialogue_engine.graph import Graph, GraphError, NodeSpec, build_graph
from dialogue_engine.state import CaptureState, DialogueState, SlotRecord
from dialogue_engine.validators import SlotValue, activity_completion


@dataclass(frozen=True)
class ActivitySpec:
    """The dialogue-engine view of one activity due this call — carries only
    IDs/keys, never a ``CareActivity``/``ActivityEvent`` ORM object, keeping
    this package DB-free."""

    activity_event_id: str  # stringified UUID, pre-allocated by the caller
    kind: str  # meal | hydration | activity | physiotherapy
    completion_prompt_key: str
    max_reasks: int = 2


def completion_node_id(activity_event_id: str) -> str:
    """The graph node id for an activity's completion question."""
    return f"activity.{activity_event_id}.completion"


def build_lifestyle_checkin(activities: Sequence[ActivitySpec]) -> Graph:
    """LS-07: one :func:`~dialogue_engine.validators.activity_completion` node
    per activity, unconditionally asked, in the order given. The caller has
    already filtered to activities actually due for this call — every node
    here is always included, matching ``build_medication_checkin``'s flat
    structure."""
    seen: set[str] = set()
    for spec in activities:
        if spec.activity_event_id in seen:
            raise GraphError(f"activity event {spec.activity_event_id!r} configured more than once")
        seen.add(spec.activity_event_id)

    specs = [
        NodeSpec(
            id=completion_node_id(spec.activity_event_id),
            slot=completion_node_id(spec.activity_event_id),
            validator=activity_completion(),
            prompt_key=spec.completion_prompt_key,
            max_reasks=spec.max_reasks,
        )
        for spec in activities
    ]
    return build_graph(specs, activated_components=frozenset())


class ActivityOutcome(enum.StrEnum):
    """A report of what the patient said about one activity this call."""

    COMPLETED = "completed"
    NOT_COMPLETED = "not_completed"
    PENDING = "pending"


@dataclass(frozen=True)
class ActivityObservation:
    """One activity's settled outcome for this call — what
    ``observe_lifestyle_checkin`` or ``missed_lifestyle_checkin`` produces,
    ready for the caller to persist."""

    activity_event_id: str
    outcome: ActivityOutcome
    #: LS-05: pain/difficulty detail on a completion, or a stated reason on a
    #: non-completion. None for PENDING, and for a completion/non-completion
    #: that carried neither.
    detail: dict[str, object] | None
    capture: CaptureState


def observe_lifestyle_checkin(
    state: DialogueState, *, activities: Sequence[ActivitySpec]
) -> tuple[ActivityObservation, ...]:
    """Read a lifestyle-checkin dialogue's captured slots into persistable
    observations. Works on a completed *or* partial state — an un-reached
    activity simply has no settled turn and is reported PENDING."""
    settled = _settled_turns_by_node(state.history)
    return tuple(
        _observe_activity(spec, settled.get(completion_node_id(spec.activity_event_id)))
        for spec in activities
    )


def missed_lifestyle_checkin(activities: Sequence[ActivitySpec]) -> tuple[ActivityObservation, ...]:
    """The missed-call path: a call that never reached the lifestyle section.
    Every due activity is recorded PENDING — never backfilled as completed or
    not, matching ``missed_medication_checkin``'s doctrine exactly."""
    return tuple(
        ActivityObservation(
            activity_event_id=spec.activity_event_id,
            outcome=ActivityOutcome.PENDING,
            detail=None,
            capture=CaptureState.NOT_CAPTURED,
        )
        for spec in activities
    )


def _settled_turns_by_node(history: Sequence[SlotRecord]) -> dict[str, SlotRecord]:
    """The last *terminal* turn per node — mirrors ``checkin._settled_turns_by_node``
    (kept as a small local copy rather than a cross-module import, so this
    module has no dependency on ``checkin.py``)."""
    settled: dict[str, SlotRecord] = {}
    for record in history:
        if record.terminal:
            settled[record.node_id] = record
    return settled


def _observe_activity(spec: ActivitySpec, record: SlotRecord | None) -> ActivityObservation:
    if record is None:
        return ActivityObservation(
            activity_event_id=spec.activity_event_id,
            outcome=ActivityOutcome.PENDING,
            detail=None,
            capture=CaptureState.NOT_CAPTURED,
        )
    if record.capture is CaptureState.VALUE:
        fields = _activity_completion_fields(record.normalised_value)
        if fields is not None:
            outcome, detail = fields
            return ActivityObservation(
                activity_event_id=spec.activity_event_id,
                outcome=outcome,
                detail=detail,
                capture=CaptureState.VALUE,
            )
        # A VALUE turn whose payload isn't one of activity_completion()'s
        # shapes: only reachable from a hand-assembled history. Honour the
        # three-state contract rather than the label.
        return ActivityObservation(
            activity_event_id=spec.activity_event_id,
            outcome=ActivityOutcome.PENDING,
            detail=None,
            capture=CaptureState.NOT_CAPTURED,
        )
    # REFUSED, or re-asks exhausted (NOT_CAPTURED): a three-state fact, no
    # outcome invented.
    return ActivityObservation(
        activity_event_id=spec.activity_event_id,
        outcome=ActivityOutcome.PENDING,
        detail=None,
        capture=record.capture,
    )


def _activity_completion_fields(
    value: SlotValue,
) -> tuple[ActivityOutcome, dict[str, object] | None] | None:
    """Interpret a settled ``activity_completion()`` payload into
    ``(outcome, detail)``, or None if it is not one of the well-formed shapes
    that validator produces."""
    if not isinstance(value, Mapping):
        return None
    completed = value.get("completed")
    if completed is True:
        detail = value.get("detail")
        return ActivityOutcome.COMPLETED, dict(detail) if isinstance(detail, Mapping) else None
    if completed is False:
        reason = value.get("reason")
        no_completion_detail: dict[str, object] | None = (
            {"reason": reason} if isinstance(reason, str) and reason else None
        )
        return ActivityOutcome.NOT_COMPLETED, no_completion_detail
    return None
