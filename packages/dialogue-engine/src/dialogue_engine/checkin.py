"""The daily check-in flow: the wellbeing opener, the configured symptom set on
its approved severity scale, and the deterministic previous-day comparison.

This module only *builds* a check-in graph out of the primitives in ``graph.py``
and *reads back* what the check-in captured. It adds no control flow to
``engine.advance`` — the graph still decides the order, the validators still
gate every answer, and an answer that will not validate is still re-asked and
then recorded ``not_captured`` rather than guessed.

Two things here are Layer-3 deterministic code by CLAUDE.md's rule, never a
model judgement:

* :func:`classify_trend` — comparing today's severity with the previous day and
  labelling the change improved / unchanged / worsened (CI-03). It is
  *description* only. How many worsened days warrant an alert is a
  clinician-authored rule in ``rules-engine``, not a decision this module makes.
* the missed-check-in path (:func:`missed_checkin`) — for a call that never
  completed, every configured symptom is recorded ``not_captured`` for the day.
  A missing observation is never backfilled as "normal" and never inferred.

A symptom the patient raises that is *not* in the configured set is captured
too, at :const:`OTHER_SYMPTOM_NODE_ID`: the patient's own words are kept
verbatim next to the structured row (``is_configured=False``, ``trend=NEW``),
matching ``symptom_reports`` in db/schema.sql — structured classification and
verbatim text side by side, neither forced into the other (CI-04).
"""

from __future__ import annotations

import enum
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from dialogue_engine.graph import Graph, GraphError, NodeSpec, build_graph
from dialogue_engine.state import CaptureState, DialogueState, SlotRecord
from dialogue_engine.validators import (
    SlotValidator,
    SlotValue,
    ValidationFailed,
    ValidationOk,
    ValidationResult,
    integer_range,
    non_empty_text,
)


class CheckInKind(enum.StrEnum):
    """Values match ``call_attempts.purpose`` in db/schema.sql so the kind drops
    straight onto the call row."""

    MORNING = "morning_checkin"
    EVENING = "evening_checkin"
    #: 4.3: no check-in graph at all — the call speaks the closing script and
    #: ends, nothing else. See voice_runner.dialogue's kind-branch.
    PROGRAMME_CLOSING = "programme_closing"


class SymptomTrend(enum.StrEnum):
    """Mirrors ``care_api.db.enums.SymptomTrend`` / db/schema.sql's
    ``symptom_trend`` by value, not by import (same deliberate decoupling as
    ``CaptureState`` in state.py), so a computed trend persists to
    ``symptom_reports.trend`` with no coupling to care-api.
    """

    IMPROVED = "improved"
    UNCHANGED = "unchanged"
    WORSENED = "worsened"
    NEW = "new"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class SymptomSpec:
    """The dialogue-engine view of a ``symptoms_config`` row (db/schema.sql).

    ``severity_prompt_key`` names the *approved* severity-scale question in the
    content library; the wording never lives here. ``scale_min`` / ``scale_max``
    are the bounds of that approved scale — the 0-10 Numeric Rating Scale by
    default, the scale ``content_service.seed.symptoms`` is written against —
    and bound only what counts as a valid answer. They are not a clinical
    threshold and say nothing about what counts as worsening.
    """

    symptom: str
    severity_prompt_key: str
    ask_order: int
    #: The approved scale id, from ``symptoms_config.scale``. Carried through to
    #: the observation so a stored severity is interpretable later.
    scale_id: str = "nrs_0_10"
    scale_min: int = 0
    scale_max: int = 10


@dataclass(frozen=True)
class SymptomObservation:
    """One symptom's settled outcome for one check-in — the shape a
    ``symptom_reports`` row is built from. ``capture`` is the three-state fact
    type: a value, an explicit refusal, or not captured. ``severity`` and
    ``verbatim`` are only ever populated alongside it, never instead of it.
    """

    symptom: str
    is_configured: bool
    capture: CaptureState
    severity: int | None
    trend: SymptomTrend
    verbatim: str | None
    scale_id: str | None


@dataclass(frozen=True)
class CheckInObservations:
    """Everything a completed, partial or missed check-in captured, ready to
    persist. ``symptoms`` holds one entry per configured symptom (always —
    an un-reached symptom is ``not_captured``, not absent) plus at most one
    ``is_configured=False`` entry for a newly reported symptom.
    """

    kind: CheckInKind
    #: True only when the dialogue reached its end. A dropped call is False.
    completed: bool
    #: The wellbeing opener's settled turn, or None if the call never got there.
    wellbeing: SlotRecord | None
    symptoms: tuple[SymptomObservation, ...]


WELLBEING_NODE_ID = "wellbeing"
OTHER_SYMPTOM_NODE_ID = "symptom.other"

_MORNING_WELLBEING_KEY = "checkin.wellbeing.morning"
_EVENING_WELLBEING_KEY = "checkin.wellbeing.evening"
_OTHER_SYMPTOM_KEY = "checkin.other_symptoms"


def severity_node_id(symptom: str) -> str:
    """The graph node id for a configured symptom's severity question."""
    return f"symptom.{symptom}.severity"


def reported_symptom() -> SlotValidator:
    """Validator for the open "anything else?" probe.

    Accepts either ``False`` (the patient has nothing to add) or a mapping
    carrying a named symptom *and* the patient's own words — both are required,
    because the point of this node is to keep the verbatim text. Anything else
    fails validation and is re-asked, never guessed.

    Normalised form: ``{"reported": False}`` or
    ``{"reported": True, "symptom": ..., "verbatim": ...}``.
    """

    def _validate(value: SlotValue) -> ValidationResult:
        if value is False:
            no_more: SlotValue = {"reported": False}
            return ValidationOk(normalised_value=no_more)
        fields = _reported_symptom_fields(value)
        if fields is not None:
            symptom, verbatim = fields
            reported: SlotValue = {
                "reported": True,
                "symptom": symptom,
                "verbatim": verbatim,
            }
            return ValidationOk(normalised_value=reported)
        return ValidationFailed(
            reason="expected a named new symptom with the patient's words, or no"
        )

    return _validate


def build_checkin(
    kind: CheckInKind,
    symptoms: Sequence[SymptomSpec],
    *,
    wellbeing_prompt_key: str,
    other_symptom_prompt_key: str = _OTHER_SYMPTOM_KEY,
    wellbeing_max_reasks: int = 2,
    severity_max_reasks: int = 2,
    other_symptom_max_reasks: int = 1,
    ask_other_symptoms: bool = True,
) -> Graph:
    """Build a standalone check-in graph: wellbeing opener → the configured
    symptom set in ``ask_order`` → an optional open probe for a symptom outside
    the set. Every node is always included — the "configured set" is already the
    result of per-patient configuration, so there are no care-plan components to
    gate here.
    """
    seen: set[str] = set()
    for spec in symptoms:
        if spec.symptom in seen:
            raise GraphError(f"symptom {spec.symptom!r} configured more than once")
        seen.add(spec.symptom)

    specs: list[NodeSpec] = [
        NodeSpec(
            id=WELLBEING_NODE_ID,
            slot=WELLBEING_NODE_ID,
            validator=non_empty_text(),
            prompt_key=wellbeing_prompt_key,
            max_reasks=wellbeing_max_reasks,
        )
    ]
    for spec in sorted(symptoms, key=lambda s: s.ask_order):
        node_id = severity_node_id(spec.symptom)
        specs.append(
            NodeSpec(
                id=node_id,
                slot=node_id,
                validator=integer_range(minimum=spec.scale_min, maximum=spec.scale_max),
                prompt_key=spec.severity_prompt_key,
                max_reasks=severity_max_reasks,
            )
        )
    if ask_other_symptoms:
        specs.append(
            NodeSpec(
                id=OTHER_SYMPTOM_NODE_ID,
                slot=OTHER_SYMPTOM_NODE_ID,
                validator=reported_symptom(),
                prompt_key=other_symptom_prompt_key,
                max_reasks=other_symptom_max_reasks,
            )
        )
    return build_graph(specs, activated_components=frozenset())


def build_morning_checkin(
    symptoms: Sequence[SymptomSpec],
    *,
    wellbeing_prompt_key: str = _MORNING_WELLBEING_KEY,
    other_symptom_prompt_key: str = _OTHER_SYMPTOM_KEY,
    ask_other_symptoms: bool = True,
) -> Graph:
    """The morning check-in: the full configured symptom set plus the open
    probe."""
    return build_checkin(
        CheckInKind.MORNING,
        symptoms,
        wellbeing_prompt_key=wellbeing_prompt_key,
        other_symptom_prompt_key=other_symptom_prompt_key,
        ask_other_symptoms=ask_other_symptoms,
    )


def build_evening_checkin(
    symptoms: Sequence[SymptomSpec],
    *,
    wellbeing_prompt_key: str = _EVENING_WELLBEING_KEY,
    other_symptom_prompt_key: str = _OTHER_SYMPTOM_KEY,
    ask_other_symptoms: bool = True,
) -> Graph:
    """The evening check-in: same shape as the morning one, evening wording, and
    typically a shorter ``symptoms`` list (the caller passes only the symptoms
    worth a second look that day)."""
    return build_checkin(
        CheckInKind.EVENING,
        symptoms,
        wellbeing_prompt_key=wellbeing_prompt_key,
        other_symptom_prompt_key=other_symptom_prompt_key,
        ask_other_symptoms=ask_other_symptoms,
    )


def classify_trend(*, current: int | None, previous: int | None) -> SymptomTrend:
    """Deterministic previous-day comparison (CI-03).

    Severity runs low-is-better (0 = the symptom is absent), so a fall is
    ``IMPROVED`` and a rise is ``WORSENED``. A missing reading on *either* day
    is ``UNKNOWN`` — never assumed unchanged (CLAUDE.md: a missing value is not
    "normal"). This labels one day's change only; consecutive-day counting and
    escalation are ``rules-engine``'s job.
    """
    if current is None or previous is None:
        return SymptomTrend.UNKNOWN
    if current < previous:
        return SymptomTrend.IMPROVED
    if current > previous:
        return SymptomTrend.WORSENED
    return SymptomTrend.UNCHANGED


def observe_checkin(
    state: DialogueState,
    *,
    kind: CheckInKind,
    symptoms: Sequence[SymptomSpec],
    previous_severity: Mapping[str, int | None] | None = None,
) -> CheckInObservations:
    """Read a check-in's captured slots into persistable observations.

    Works on a completed *or* a partial dialogue state — an un-reached symptom
    simply has no settled turn and is reported ``not_captured``. ``kind`` and
    ``symptoms`` must match the graph the state was walked on.

    ``previous_severity`` maps a configured symptom name to the severity it was
    last recorded at with ``capture == 'value'`` (``None`` where there is no
    such prior reading). The caller derives it from ``symptom_reports``; this
    module never reads a database.
    """
    prior = previous_severity or {}
    settled = _settled_turns_by_node(state.history)

    observations: list[SymptomObservation] = []
    for spec in sorted(symptoms, key=lambda s: s.ask_order):
        record = settled.get(severity_node_id(spec.symptom))
        observations.append(_observe_configured_symptom(spec, record, prior.get(spec.symptom)))

    other = settled.get(OTHER_SYMPTOM_NODE_ID)
    if other is not None and other.capture is CaptureState.VALUE:
        fields = _reported_symptom_fields(other.normalised_value)
        if fields is not None:
            symptom, verbatim = fields
            observations.append(
                SymptomObservation(
                    symptom=symptom,
                    is_configured=False,
                    capture=CaptureState.VALUE,
                    severity=None,
                    trend=SymptomTrend.NEW,
                    verbatim=verbatim,
                    scale_id=None,
                )
            )

    return CheckInObservations(
        kind=kind,
        completed=state.current_node_id is None,
        wellbeing=settled.get(WELLBEING_NODE_ID),
        symptoms=tuple(observations),
    )


def missed_checkin(kind: CheckInKind, symptoms: Sequence[SymptomSpec]) -> CheckInObservations:
    """The missed-check-in path: a call that never completed (no answer,
    unreachable, declined, or dropped before the opener).

    Every configured symptom is recorded ``not_captured`` for the day — the day
    is not skipped and the values are not left absent, because "we did not reach
    the patient" is itself a fact downstream needs (CLAUDE.md: a missing vital
    is never treated as normal). No new-symptom entry: nothing was reported.
    The caller records the call disposition separately on ``call_attempts``.
    """
    return CheckInObservations(
        kind=kind,
        completed=False,
        wellbeing=None,
        symptoms=tuple(
            SymptomObservation(
                symptom=spec.symptom,
                is_configured=True,
                capture=CaptureState.NOT_CAPTURED,
                severity=None,
                trend=SymptomTrend.UNKNOWN,
                verbatim=None,
                scale_id=spec.scale_id,
            )
            for spec in sorted(symptoms, key=lambda s: s.ask_order)
        ),
    )


def _settled_turns_by_node(history: Sequence[SlotRecord]) -> dict[str, SlotRecord]:
    """The last *terminal* turn per node — the settled outcome for that
    question. In-progress re-ask turns are ignored; a later terminal turn for
    the same node supersedes an earlier one (the same view ``state.resume``
    takes of what is done)."""
    settled: dict[str, SlotRecord] = {}
    for record in history:
        if record.terminal:
            settled[record.node_id] = record
    return settled


def _observe_configured_symptom(
    spec: SymptomSpec, record: SlotRecord | None, previous: int | None
) -> SymptomObservation:
    if record is None:
        return _not_captured(spec)
    if record.capture is CaptureState.VALUE:
        severity = _as_severity(record.normalised_value)
        if severity is None:
            # A VALUE turn with a payload that is not a whole number: only
            # reachable from a hand-assembled history, since the graph's
            # validator is integer_range. Honour the three-state contract
            # rather than the label.
            return _not_captured(spec)
        return SymptomObservation(
            symptom=spec.symptom,
            is_configured=True,
            capture=CaptureState.VALUE,
            severity=severity,
            trend=classify_trend(current=severity, previous=previous),
            verbatim=None,
            scale_id=spec.scale_id,
        )
    # REFUSED, or re-asks exhausted (NOT_CAPTURED): a three-state fact with no
    # severity and no trend to compare.
    return SymptomObservation(
        symptom=spec.symptom,
        is_configured=True,
        capture=record.capture,
        severity=None,
        trend=SymptomTrend.UNKNOWN,
        verbatim=None,
        scale_id=spec.scale_id,
    )


def _not_captured(spec: SymptomSpec) -> SymptomObservation:
    return SymptomObservation(
        symptom=spec.symptom,
        is_configured=True,
        capture=CaptureState.NOT_CAPTURED,
        severity=None,
        trend=SymptomTrend.UNKNOWN,
        verbatim=None,
        scale_id=spec.scale_id,
    )


def _as_severity(value: SlotValue) -> int | None:
    """A whole-number severity, or None if the payload is not one. ``bool`` is
    excluded even though it is an ``int`` subclass — a yes/no must never read as
    0 or 1."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def _reported_symptom_fields(value: SlotValue) -> tuple[str, str] | None:
    """Pull ``(symptom, verbatim)`` out of a raw "other symptoms" answer, or
    None if it is not a well-formed new-symptom report. Shared by
    :func:`reported_symptom` and :func:`observe_checkin` so both read the shape
    the same way."""
    if not isinstance(value, Mapping):
        return None
    symptom = value.get("symptom")
    verbatim = value.get("verbatim")
    if (
        isinstance(symptom, str)
        and symptom.strip()
        and isinstance(verbatim, str)
        and verbatim.strip()
    ):
        return symptom.strip(), verbatim.strip()
    return None
