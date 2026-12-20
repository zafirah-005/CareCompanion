"""Appointment attendance confirmation (AP-03): the RSVP that follows the
lead-time reminder — confirmed, declined, or a reschedule request. Read as the
"attendance confirmation" the prompt pairs with the reminder, not a
post-appointment "did you actually go" check (that pairs with ``ATTENDED``/
``MISSED``, which stay unused here for whatever later phase adds that
check-in).

One node per appointment, its answer collapsed into a single multi-shape
validator (:func:`dialogue_engine.validators.attendance_confirmation`) — same
shape as ``medication.py``.

This module only *builds* an appointment-checkin graph out of the primitives
in ``graph.py`` and *reads back* what it captured — same doctrine as
``checkin.py`` and ``medication.py``.
"""

from __future__ import annotations

import enum
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from dialogue_engine.graph import Graph, GraphError, NodeSpec, build_graph
from dialogue_engine.state import CaptureState, DialogueState, SlotRecord
from dialogue_engine.validators import SlotValue, attendance_confirmation

_DEFAULT_CONFIRM_PROMPT_KEY = "appointments.confirm_attendance"


@dataclass(frozen=True)
class AppointmentSpec:
    """The dialogue-engine view of one appointment due this call — carries
    only IDs/keys, never an ``Appointment`` ORM object, keeping this package
    DB-free."""

    appointment_id: str  # stringified UUID
    confirm_prompt_key: str = _DEFAULT_CONFIRM_PROMPT_KEY
    max_reasks: int = 2


def attendance_node_id(appointment_id: str) -> str:
    """The graph node id for an appointment's attendance question."""
    return f"appointment.{appointment_id}.attendance"


def build_appointment_checkin(appointments: Sequence[AppointmentSpec]) -> Graph:
    """AP-03: one :func:`~dialogue_engine.validators.attendance_confirmation`
    node per appointment, unconditionally asked, in the order given."""
    seen: set[str] = set()
    for spec in appointments:
        if spec.appointment_id in seen:
            raise GraphError(f"appointment {spec.appointment_id!r} configured more than once")
        seen.add(spec.appointment_id)

    specs = [
        NodeSpec(
            id=attendance_node_id(spec.appointment_id),
            slot=attendance_node_id(spec.appointment_id),
            validator=attendance_confirmation(),
            prompt_key=spec.confirm_prompt_key,
            max_reasks=spec.max_reasks,
        )
        for spec in appointments
    ]
    return build_graph(specs, activated_components=frozenset())


class AppointmentOutcome(enum.StrEnum):
    """A report of what the patient said about one appointment this call —
    mirrors the relevant subset of ``care_api.db.enums.AppointmentState`` by
    value, not by import (same deliberate decoupling as ``DoseOutcome``),
    plus ``PENDING`` for an un-reached or unresolved appointment."""

    CONFIRMED = "confirmed"
    DECLINED = "declined"
    RESCHEDULE_REQUESTED = "reschedule_requested"
    PENDING = "pending"


@dataclass(frozen=True)
class AppointmentObservation:
    """One appointment's settled outcome for this call — what
    ``observe_appointment_checkin`` or ``missed_appointment_checkin``
    produces, ready for the caller to persist."""

    appointment_id: str
    outcome: AppointmentOutcome
    capture: CaptureState


def observe_appointment_checkin(
    state: DialogueState, *, appointments: Sequence[AppointmentSpec]
) -> tuple[AppointmentObservation, ...]:
    """Read an appointment-checkin dialogue's captured slots into persistable
    observations. Works on a completed *or* partial state — an un-reached
    appointment simply has no settled turn and is reported PENDING."""
    settled = _settled_turns_by_node(state.history)
    return tuple(
        _observe_appointment(spec, settled.get(attendance_node_id(spec.appointment_id)))
        for spec in appointments
    )


def missed_appointment_checkin(
    appointments: Sequence[AppointmentSpec],
) -> tuple[AppointmentObservation, ...]:
    """The missed-call path: a call that never reached the appointments
    section. Every due appointment is recorded PENDING — its ``Appointment``
    row is simply left unchanged by the caller, since there is no per-attempt
    row here to write ``NOT_CAPTURED`` onto (unlike doses/vitals/activities)."""
    return tuple(
        AppointmentObservation(
            appointment_id=spec.appointment_id,
            outcome=AppointmentOutcome.PENDING,
            capture=CaptureState.NOT_CAPTURED,
        )
        for spec in appointments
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


def _observe_appointment(
    spec: AppointmentSpec, record: SlotRecord | None
) -> AppointmentObservation:
    if record is None:
        return AppointmentObservation(
            appointment_id=spec.appointment_id,
            outcome=AppointmentOutcome.PENDING,
            capture=CaptureState.NOT_CAPTURED,
        )
    if record.capture is CaptureState.VALUE:
        outcome = _attendance_confirmation_outcome(record.normalised_value)
        if outcome is not None:
            return AppointmentObservation(
                appointment_id=spec.appointment_id,
                outcome=outcome,
                capture=CaptureState.VALUE,
            )
        # A VALUE turn whose payload isn't one of attendance_confirmation()'s
        # shapes: only reachable from a hand-assembled history. Honour the
        # three-state contract rather than the label.
        return AppointmentObservation(
            appointment_id=spec.appointment_id,
            outcome=AppointmentOutcome.PENDING,
            capture=CaptureState.NOT_CAPTURED,
        )
    # REFUSED, or re-asks exhausted (NOT_CAPTURED): a three-state fact, no
    # outcome invented.
    return AppointmentObservation(
        appointment_id=spec.appointment_id,
        outcome=AppointmentOutcome.PENDING,
        capture=record.capture,
    )


def _attendance_confirmation_outcome(value: SlotValue) -> AppointmentOutcome | None:
    """Interpret a settled ``attendance_confirmation()`` payload into an
    :class:`AppointmentOutcome`, or None if it is not one of the well-formed
    shapes that validator produces."""
    if not isinstance(value, Mapping):
        return None
    if value.get("attending") is True:
        return AppointmentOutcome.CONFIRMED
    if value.get("attending") is False:
        if value.get("reschedule") is True:
            return AppointmentOutcome.RESCHEDULE_REQUESTED
        if value.get("reschedule") is False:
            return AppointmentOutcome.DECLINED
    return None
