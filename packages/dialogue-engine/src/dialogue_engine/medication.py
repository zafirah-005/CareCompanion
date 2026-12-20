"""Medication dose confirmation: reminders at each scheduled dose, recording
taken / missed / pending with a stated reason, and "remind me later"
rescheduling within a clinically permitted window (MD-11..14).

This module only *builds* a medication-confirmation graph out of the
primitives in ``graph.py`` and *reads back* what it captured — same doctrine
as ``checkin.py``. There is no branching in ``graph.py`` (nodes are strictly
linear), so "did you take it?" and "if not, why or remind me later?" are
collapsed into ONE node whose validator (:func:`dialogue_engine.validators.dose_confirmation`)
accepts multiple answer shapes, exactly as ``checkin.reported_symptom`` already
does for its own open probe.

:func:`decide_deferral` is Layer-3 deterministic code by CLAUDE.md's rule,
never a model judgement — it is pure (the clock is passed in as
``requested_at``, never read internally), matching ``checkin.classify_trend``
and the rules-engine purity doctrine exactly. It is meant to be the single
source of truth for deferral eligibility, callable both from a live call (no
DB access here) and from care-api's persistence layer, so this arithmetic
never has two divergent implementations.
"""

from __future__ import annotations

import datetime
import enum
from collections.abc import Sequence
from dataclasses import dataclass

from dialogue_engine.graph import Graph, NodeSpec, build_graph
from dialogue_engine.state import CaptureState, DialogueState, SlotRecord
from dialogue_engine.validators import SlotValue, dose_confirmation

_DEFAULT_CONFIRM_PROMPT_KEY = "medication.confirm_taken"

#: MD-14: the two fixed, factual refusal reasons `decide_deferral` can return —
#: module-level constants so `services/dose.py` (care-api) and its tests
#: reference the same strings rather than re-deriving them.
CAP_REACHED_REASON = "deferral cap reached"
WINDOW_ELAPSED_REASON = "deferral window elapsed"

#: MD-07 equivalent for the dose-confirmation node: a patient who refuses to
#: say whether they took a dose is a three-state fact, never inferred as a
#: value — this fixed internal marker is a DoseEvent.reason value, never
#: spoken back to the patient (it is not content-library text).
DECLINED_TO_ANSWER_REASON = "patient declined to answer"


@dataclass(frozen=True)
class DoseSpec:
    """The dialogue-engine view of one due dose — carries only IDs/keys, never
    a ``DoseEvent`` ORM object, keeping this package DB-free."""

    dose_event_id: str  # stringified UUID
    confirm_prompt_key: str = _DEFAULT_CONFIRM_PROMPT_KEY
    max_reasks: int = 2


def confirm_node_id(dose_event_id: str) -> str:
    """The graph node id for a dose's confirmation question."""
    return f"dose.{dose_event_id}.confirm"


def build_medication_checkin(doses: Sequence[DoseSpec]) -> Graph:
    """Build a standalone medication-confirmation graph: one
    :func:`~dialogue_engine.validators.dose_confirmation` node per due dose,
    unconditionally asked, in the order given. The caller has already
    filtered to doses actually due for this call — every node here is always
    included, matching ``build_checkin``'s flat structure."""
    specs = [
        NodeSpec(
            id=confirm_node_id(spec.dose_event_id),
            slot=confirm_node_id(spec.dose_event_id),
            validator=dose_confirmation(),
            prompt_key=spec.confirm_prompt_key,
            max_reasks=spec.max_reasks,
        )
        for spec in doses
    ]
    return build_graph(specs, activated_components=frozenset())


class DoseOutcome(enum.StrEnum):
    """Mirrors ``care_api.db.enums.DoseState`` by value, not by import (same
    deliberate decoupling as ``CaptureState``/``SymptomTrend``), plus
    ``DEFERRAL_REQUESTED`` — a report of what the patient *said*, distinct
    from ``DEFERRED`` (the *decided* outcome, only known once
    :func:`decide_deferral` has been consulted with the schedule's real
    numbers, which this DB-free package never has)."""

    TAKEN = "taken"
    MISSED = "missed"
    DEFERRAL_REQUESTED = "deferral_requested"
    PENDING = "pending"


@dataclass(frozen=True)
class DoseObservation:
    """One dose's settled outcome for this call — what ``observe_medication_checkin``
    or ``missed_medication_checkin`` produces, ready for the caller to persist
    (and, for ``DEFERRAL_REQUESTED``, to resolve via ``decide_deferral``)."""

    dose_event_id: str
    outcome: DoseOutcome
    #: Set for MISSED with a stated reason, or the fixed DECLINED_TO_ANSWER_REASON
    #: marker. None for TAKEN, DEFERRAL_REQUESTED, and an un-reached PENDING.
    reason: str | None
    capture: CaptureState


def observe_medication_checkin(
    state: DialogueState, *, doses: Sequence[DoseSpec]
) -> tuple[DoseObservation, ...]:
    """Read a medication-confirmation dialogue's captured slots into
    persistable observations. Works on a completed *or* partial state — an
    un-reached dose simply has no settled turn and is reported PENDING."""
    settled = _settled_turns_by_node(state.history)
    return tuple(
        _observe_dose(spec, settled.get(confirm_node_id(spec.dose_event_id))) for spec in doses
    )


def missed_medication_checkin(doses: Sequence[DoseSpec]) -> tuple[DoseObservation, ...]:
    """The missed-call path: a call that never reached the medication section.
    Every due dose is recorded PENDING — never backfilled as taken or missed,
    matching ``checkin.missed_checkin``'s doctrine exactly."""
    return tuple(
        DoseObservation(
            dose_event_id=spec.dose_event_id,
            outcome=DoseOutcome.PENDING,
            reason=None,
            capture=CaptureState.NOT_CAPTURED,
        )
        for spec in doses
    )


@dataclass(frozen=True)
class DeferralGranted:
    new_scheduled_for: datetime.datetime


@dataclass(frozen=True)
class DeferralRefused:
    reason: str


DeferralDecision = DeferralGranted | DeferralRefused


def decide_deferral(
    *,
    requested_at: datetime.datetime,
    scheduled_for: datetime.datetime,
    deferral_window_minutes: int,
    deferral_count_so_far: int,
    max_deferrals: int,
    reschedule_after_minutes: int = 30,
) -> DeferralDecision:
    """MD-14: pure — the clock is the caller's ``requested_at``, never read
    internally. Refuses at the clinician-set cap or once the clinician-set
    window has elapsed; otherwise grants a reschedule that never exceeds the
    window's end. ``reschedule_after_minutes`` is scheduling mechanics (how
    soon to try again), not a clinical parameter — those are
    ``deferral_window_minutes``/``max_deferrals``, both already clinician-set
    on ``MedicationSchedule``.
    """
    if deferral_count_so_far >= max_deferrals:
        return DeferralRefused(reason=CAP_REACHED_REASON)

    window_end = scheduled_for + datetime.timedelta(minutes=deferral_window_minutes)
    if requested_at >= window_end:
        return DeferralRefused(reason=WINDOW_ELAPSED_REASON)

    proposed = requested_at + datetime.timedelta(minutes=reschedule_after_minutes)
    return DeferralGranted(new_scheduled_for=min(proposed, window_end))


def _settled_turns_by_node(history: Sequence[SlotRecord]) -> dict[str, SlotRecord]:
    """The last *terminal* turn per node — mirrors ``checkin._settled_turns_by_node``
    (kept as a small local copy rather than a cross-module import, so this
    module has no dependency on ``checkin.py``)."""
    settled: dict[str, SlotRecord] = {}
    for record in history:
        if record.terminal:
            settled[record.node_id] = record
    return settled


def _observe_dose(spec: DoseSpec, record: SlotRecord | None) -> DoseObservation:
    if record is None:
        return DoseObservation(
            dose_event_id=spec.dose_event_id,
            outcome=DoseOutcome.PENDING,
            reason=None,
            capture=CaptureState.NOT_CAPTURED,
        )
    if record.capture is CaptureState.VALUE:
        fields = _dose_confirmation_fields(record.normalised_value)
        if fields is not None:
            outcome, reason = fields
            return DoseObservation(
                dose_event_id=spec.dose_event_id,
                outcome=outcome,
                reason=reason,
                capture=CaptureState.VALUE,
            )
        # A VALUE turn whose payload isn't one of dose_confirmation()'s shapes:
        # only reachable from a hand-assembled history. Honour the three-state
        # contract rather than the label.
        return DoseObservation(
            dose_event_id=spec.dose_event_id,
            outcome=DoseOutcome.PENDING,
            reason=None,
            capture=CaptureState.NOT_CAPTURED,
        )
    if record.capture is CaptureState.REFUSED:
        return DoseObservation(
            dose_event_id=spec.dose_event_id,
            outcome=DoseOutcome.PENDING,
            reason=DECLINED_TO_ANSWER_REASON,
            capture=CaptureState.REFUSED,
        )
    # NOT_CAPTURED: re-asks exhausted — a three-state fact, no reason invented.
    return DoseObservation(
        dose_event_id=spec.dose_event_id,
        outcome=DoseOutcome.PENDING,
        reason=None,
        capture=CaptureState.NOT_CAPTURED,
    )


def _dose_confirmation_fields(value: SlotValue) -> tuple[DoseOutcome, str | None] | None:
    """Interpret a settled ``dose_confirmation()`` payload into
    ``(outcome, reason)``, or None if it is not one of the well-formed shapes
    that validator produces."""
    if value == {"taken": True}:
        return DoseOutcome.TAKEN, None
    if isinstance(value, dict) and value.get("taken") is False:
        if value.get("defer") is True:
            return DoseOutcome.DEFERRAL_REQUESTED, None
        reason = value.get("reason")
        if isinstance(reason, str) and reason:
            return DoseOutcome.MISSED, reason
    return None
