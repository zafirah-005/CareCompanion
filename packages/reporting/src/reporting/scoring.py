"""PR-01: the daily Care Progress score. Pure — no I/O, no clock, no
randomness, no model — same discipline ``rules_engine.evaluate`` is held to,
for the same reason: a score must be replayable from its inputs alone.

``COMPONENT_NAMES`` is the single vocabulary this module, ``care_api.services
.progress`` (weight validation) and the dashboard understand. It is
deliberately the four components named in docs/prompts.md §4.2 — medication,
check-in, activity, hydration — not the broader
``care_api.services.care_plan.CARE_PLAN_COMPONENTS`` (which also has meal,
physiotherapy, vitals, appointments): this module's own considered,
documented scope, not a quoted spec.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from reporting.components import DailyComponentFacts

COMPONENT_NAMES: tuple[str, ...] = ("medication", "check_in", "activity", "hydration")

#: This module's own considered, documented default (docs/prompts.md gives the
#: four components to weight, not numbers) — overridable per programme via
#: ``care_api.services.progress.set_progress_weights``.
DEFAULT_WEIGHTS: dict[str, Decimal] = {
    "medication": Decimal("0.40"),
    "check_in": Decimal("0.30"),
    "activity": Decimal("0.15"),
    "hydration": Decimal("0.15"),
}


class InvalidWeightsError(ValueError):
    """A weights mapping named a component this module doesn't score, or gave
    it a negative weight. A clinician-authoring error, caught here rather
    than silently ignored."""


@dataclass(frozen=True)
class ComponentScore:
    ratio: Decimal | None
    #: The weight IN FORCE for this component, before renormalisation —
    #: exactly what gets persisted to ``care_progress_daily.weights_used``.
    weight: Decimal
    #: This component's share of the final 0-100 score. 0 whenever ``ratio``
    #: is None — nothing scheduled means nothing contributed, never a
    #: fabricated 0% counted against the patient.
    contribution: Decimal


@dataclass(frozen=True)
class CareProgressResult:
    #: None iff no component with a nonzero weight had anything scheduled
    #: that day — there is nothing to score, not a 0 (CLAUDE.md: never guess
    #: a missing value). Callers must not persist a row for that day.
    score: Decimal | None
    components: dict[str, ComponentScore]
    weights_used: dict[str, Decimal]


def score_day(facts: DailyComponentFacts, weights: Mapping[str, Decimal]) -> CareProgressResult:
    """A 0-100 score from ``facts``, weighted by ``weights``.

    A component with nothing scheduled that day (``ratio is None``) is
    excluded from the score rather than counted as a 0 — same rule
    ``services/adherence.py`` already applies to a single component. Its
    weight is redistributed proportionally across the components that DID
    have something scheduled, so the remaining weights still sum to 1: this
    module's own considered, documented choice, same footing as
    ``adherence.py``'s ``adherence_ratio`` itself.

    If every weighted component is ``None`` (nothing schedulable at all, or
    every scheduled component's weight is 0), ``score`` is ``None`` rather
    than a fabricated 0.
    """
    unknown = set(weights) - set(COMPONENT_NAMES)
    if unknown:
        raise InvalidWeightsError(f"unknown component(s) in weights: {sorted(unknown)}")
    if any(w < 0 for w in weights.values()):
        raise InvalidWeightsError("weights must be non-negative")

    full_weights = {name: Decimal(weights.get(name, 0)) for name in COMPONENT_NAMES}
    ratios = facts.ratios()

    present_weight_total = sum(
        (full_weights[name] for name in COMPONENT_NAMES if ratios[name] is not None), Decimal(0)
    )

    if present_weight_total <= 0:
        components = {
            name: ComponentScore(
                ratio=ratios[name], weight=full_weights[name], contribution=Decimal(0)
            )
            for name in COMPONENT_NAMES
        }
        return CareProgressResult(score=None, components=components, weights_used=full_weights)

    components = {}
    score = Decimal(0)
    for name in COMPONENT_NAMES:
        ratio = ratios[name]
        weight = full_weights[name]
        if ratio is None:
            components[name] = ComponentScore(ratio=None, weight=weight, contribution=Decimal(0))
            continue
        renormalised_weight = weight / present_weight_total
        contribution = renormalised_weight * ratio * Decimal(100)
        components[name] = ComponentScore(ratio=ratio, weight=weight, contribution=contribution)
        score += contribution

    return CareProgressResult(score=score, components=components, weights_used=full_weights)
