"""Voice-captured vitals: a numeric capture, then a read-back confirmation
(VT-01/02/03/05).

``graph.py`` is deliberately non-branching (see ``medication.py``'s docstring),
but read-back is inherently two turns: state the value, then yes/no on it. So
unlike ``medication.py`` (one node per dose, collapsing multi-shape answers
into that single node's validator), this module uses TWO static linear nodes
per vital — capture then confirm — and puts the interpretation of "what does
an answer to the confirm node even mean here" in ``observe_vitals_checkin``,
not in the graph. In particular: if the capture turn didn't yield a value
(refused, or re-asks exhausted), there is nothing to read back, so the confirm
turn's answer — whatever a live call happens to produce for it — is
deliberately discarded. Knowing not to *speak* the confirm prompt when there's
nothing to confirm is voice-runner's job once that integration exists; this
library only defines what the two turns mean.

This module only *builds* a vitals-checkin graph out of the primitives in
``graph.py`` and *reads back* what it captured — same doctrine as
``checkin.py`` and ``medication.py``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from dialogue_engine.graph import Graph, GraphError, NodeSpec, build_graph
from dialogue_engine.state import CaptureState, DialogueState, SlotRecord
from dialogue_engine.validators import numeric_range, yes_no

_DEFAULT_CAPTURE_PROMPT_KEY = "vitals.capture"
_DEFAULT_CONFIRM_PROMPT_KEY = "vitals.confirm_readback"


@dataclass(frozen=True)
class VitalSpec:
    """The dialogue-engine view of one vital due this call — carries only IDs
    and the clinician-set plausible range, never a ``VitalsConfig``/
    ``VitalReading`` ORM object, keeping this package DB-free."""

    vital_reading_id: str  # stringified UUID, pre-allocated by the caller
    plausible_min: float
    plausible_max: float
    capture_prompt_key: str = _DEFAULT_CAPTURE_PROMPT_KEY
    confirm_prompt_key: str = _DEFAULT_CONFIRM_PROMPT_KEY
    max_reasks: int = 2


def capture_node_id(vital_reading_id: str) -> str:
    """The graph node id for a vital's capture question."""
    return f"vital.{vital_reading_id}.capture"


def confirm_node_id(vital_reading_id: str) -> str:
    """The graph node id for a vital's read-back confirmation question."""
    return f"vital.{vital_reading_id}.confirm"


def build_vitals_checkin(vitals: Sequence[VitalSpec]) -> Graph:
    """VT-01/02: two nodes per vital — capture (``numeric_range(plausible_min,
    plausible_max)``, closing over the patient's clinician-set bounds per
    ``validators.py``'s own documented intent) then confirm (``yes_no()``). An
    implausible reading fails the capture node's validator and is re-asked by
    ``engine.advance()``'s existing policy, then ``NOT_CAPTURED`` — no new
    re-ask or escalation logic needed here; this satisfies VT-02 by
    construction."""
    seen: set[str] = set()
    for spec in vitals:
        if spec.vital_reading_id in seen:
            raise GraphError(f"vital reading {spec.vital_reading_id!r} configured more than once")
        seen.add(spec.vital_reading_id)

    specs: list[NodeSpec] = []
    for spec in vitals:
        specs.append(
            NodeSpec(
                id=capture_node_id(spec.vital_reading_id),
                slot=capture_node_id(spec.vital_reading_id),
                validator=numeric_range(minimum=spec.plausible_min, maximum=spec.plausible_max),
                prompt_key=spec.capture_prompt_key,
                max_reasks=spec.max_reasks,
            )
        )
        specs.append(
            NodeSpec(
                id=confirm_node_id(spec.vital_reading_id),
                slot=confirm_node_id(spec.vital_reading_id),
                validator=yes_no(),
                prompt_key=spec.confirm_prompt_key,
                max_reasks=spec.max_reasks,
            )
        )
    return build_graph(specs, activated_components=frozenset())


@dataclass(frozen=True)
class VitalObservation:
    """One vital's settled outcome for this call — what
    ``observe_vitals_checkin`` or ``missed_vitals_checkin`` produces, ready
    for the caller to persist. An unconfirmed reading is never recorded as a
    ``value`` (VT-01/05)."""

    vital_reading_id: str
    capture: CaptureState
    value: float | None
    confirmed_by_readback: bool


def observe_vitals_checkin(
    state: DialogueState, *, vitals: Sequence[VitalSpec]
) -> tuple[VitalObservation, ...]:
    """VT-01/05: per vital, look at the capture turn first.

    * capture turn REFUSED, or re-asks exhausted -> ``capture`` is that state,
      ``value=None``, ``confirmed_by_readback=False``. The confirm turn's
      answer (whatever it is) is deliberately ignored here — there is nothing
      to confirm.
    * capture turn produced a value -> look at the confirm turn:
        * confirm ``True`` -> ``capture=VALUE``, ``value=<captured>``,
          ``confirmed_by_readback=True``.
        * confirm ``False``, or confirm REFUSED/NOT_CAPTURED -> ``capture=
          NOT_CAPTURED``, ``value=None``, ``confirmed_by_readback=False``. An
          unconfirmed reading is not a fact — never recorded as a value, never
          guessed as correct.
    """
    settled = _settled_turns_by_node(state.history)
    return tuple(
        _observe_vital(
            spec,
            capture_record=settled.get(capture_node_id(spec.vital_reading_id)),
            confirm_record=settled.get(confirm_node_id(spec.vital_reading_id)),
        )
        for spec in vitals
    )


def missed_vitals_checkin(vitals: Sequence[VitalSpec]) -> tuple[VitalObservation, ...]:
    """The missed-call path: a call that never happened. Every vital is
    NOT_CAPTURED, ``value=None``, ``confirmed_by_readback=False`` — mirrors
    ``missed_medication_checkin``."""
    return tuple(
        VitalObservation(
            vital_reading_id=spec.vital_reading_id,
            capture=CaptureState.NOT_CAPTURED,
            value=None,
            confirmed_by_readback=False,
        )
        for spec in vitals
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


def _observe_vital(
    spec: VitalSpec,
    *,
    capture_record: SlotRecord | None,
    confirm_record: SlotRecord | None,
) -> VitalObservation:
    if capture_record is None:
        return VitalObservation(
            vital_reading_id=spec.vital_reading_id,
            capture=CaptureState.NOT_CAPTURED,
            value=None,
            confirmed_by_readback=False,
        )
    if capture_record.capture is not CaptureState.VALUE:
        # REFUSED, or re-asks exhausted: nothing was captured, so there is
        # nothing to read back — the confirm turn's answer is not consulted.
        return VitalObservation(
            vital_reading_id=spec.vital_reading_id,
            capture=capture_record.capture,
            value=None,
            confirmed_by_readback=False,
        )

    captured_value = _as_value(capture_record.normalised_value)
    if captured_value is None:
        # Only reachable from a hand-assembled history — numeric_range()
        # never produces a non-numeric VALUE payload.
        return VitalObservation(
            vital_reading_id=spec.vital_reading_id,
            capture=CaptureState.NOT_CAPTURED,
            value=None,
            confirmed_by_readback=False,
        )

    if (
        confirm_record is not None
        and confirm_record.capture is CaptureState.VALUE
        and confirm_record.normalised_value is True
    ):
        return VitalObservation(
            vital_reading_id=spec.vital_reading_id,
            capture=CaptureState.VALUE,
            value=captured_value,
            confirmed_by_readback=True,
        )
    # confirm False, REFUSED, or NOT_CAPTURED: an unconfirmed reading is not a
    # fact — never recorded as a value, never guessed as correct.
    return VitalObservation(
        vital_reading_id=spec.vital_reading_id,
        capture=CaptureState.NOT_CAPTURED,
        value=None,
        confirmed_by_readback=False,
    )


def _as_value(value: object) -> float | None:
    """A plausible numeric reading, or None if the payload is not one. ``bool``
    is excluded even though it is an ``int`` subclass — the same guard
    ``numeric_range()`` itself applies."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    return None
