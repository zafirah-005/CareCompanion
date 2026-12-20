"""Pure ``SlotValue -> ValidationResult`` functions.

No I/O, no clock, no randomness, no model — same purity doctrine as
``rules-engine`` (CLAUDE.md). A validator is built by a small factory so a real
caller can close over patient-specific bounds (VT-03: "thresholds are per-patient,
set by a clinician") without this package ever needing to know about
``VitalsConfig`` or any other care-api type, e.g.::

    numeric_range(minimum=float(cfg.plausible_min), maximum=float(cfg.plausible_max))
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

#: A JSON value, recursively — what an extractor may hand a validator and what a
#: validator may normalise it to. No ``Any``: every shape a slot answer can take
#: is one of these.
SlotValue = str | int | float | bool | None | dict[str, "SlotValue"] | list["SlotValue"]


@dataclass(frozen=True)
class ValidationOk:
    normalised_value: SlotValue


@dataclass(frozen=True)
class ValidationFailed:
    reason: str


ValidationResult = ValidationOk | ValidationFailed

SlotValidator = Callable[[SlotValue], ValidationResult]


def yes_no() -> SlotValidator:
    """Accepts a bool, or a string like "yes"/"no"/"y"/"n" (case-insensitive)."""

    def _validate(value: SlotValue) -> ValidationResult:
        if isinstance(value, bool):
            return ValidationOk(normalised_value=value)
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"yes", "y", "true"}:
                return ValidationOk(normalised_value=True)
            if lowered in {"no", "n", "false"}:
                return ValidationOk(normalised_value=False)
        return ValidationFailed(reason="expected yes or no")

    return _validate


def numeric_range(*, minimum: float, maximum: float) -> SlotValidator:
    """Accepts an int or float within [minimum, maximum]. Bools are explicitly
    excluded even though ``bool`` is a subclass of ``int`` in Python — a yes/no
    answer must never silently pass as 0/1 here."""

    def _validate(value: SlotValue) -> ValidationResult:
        if isinstance(value, bool) or not isinstance(value, int | float):
            return ValidationFailed(reason="expected a number")
        if minimum <= value <= maximum:
            return ValidationOk(normalised_value=value)
        return ValidationFailed(reason=f"expected a value between {minimum} and {maximum}")

    return _validate


def integer_range(*, minimum: int, maximum: int) -> SlotValidator:
    """Accepts a whole number within [minimum, maximum]. Floats are rejected, not
    rounded — a severity scale is defined on whole numbers, and "seven and a
    half" is a re-ask, not a silent 7 or 8. Bools are excluded for the same
    reason ``numeric_range`` excludes them: a yes/no must never pass as 0/1."""

    def _validate(value: SlotValue) -> ValidationResult:
        if isinstance(value, bool) or not isinstance(value, int):
            return ValidationFailed(reason="expected a whole number")
        if minimum <= value <= maximum:
            return ValidationOk(normalised_value=value)
        return ValidationFailed(reason=f"expected a whole number between {minimum} and {maximum}")

    return _validate


def non_empty_text() -> SlotValidator:
    """Accepts any string with non-whitespace content; normalises by trimming."""

    def _validate(value: SlotValue) -> ValidationResult:
        if isinstance(value, str) and value.strip():
            return ValidationOk(normalised_value=value.strip())
        return ValidationFailed(reason="expected non-empty text")

    return _validate


def dose_confirmation() -> SlotValidator:
    """MD-12/13/14: collapses "did you take it?" and "why not / remind me
    later?" into one node's answer, since ``graph.py`` has no branching
    primitive — the same reason ``checkin.reported_symptom`` handles multiple
    shapes in one validator.

    Accepts:
      ``True``                      -> ``{"taken": True}``
      ``{"defer": True}``           -> ``{"taken": False, "defer": True}``
      ``{"reason": "<non-empty>"}`` -> ``{"taken": False, "defer": False, "reason": "<stripped>"}``

    Anything else (including ``False`` alone, or a blank ``reason``) fails
    validation — re-asked, then ``NOT_CAPTURED``, never guessed. The
    extractor, not this validator, is responsible for classifying the raw
    utterance into one of these shapes (Layer 1) before this validator ever
    sees it, exactly as ``reported_symptom`` already expects.
    """

    def _validate(value: SlotValue) -> ValidationResult:
        if value is True:
            taken: SlotValue = {"taken": True}
            return ValidationOk(normalised_value=taken)
        if isinstance(value, Mapping):
            if value.get("defer") is True:
                deferred: SlotValue = {"taken": False, "defer": True}
                return ValidationOk(normalised_value=deferred)
            reason = value.get("reason")
            if isinstance(reason, str) and reason.strip():
                missed: SlotValue = {"taken": False, "defer": False, "reason": reason.strip()}
                return ValidationOk(normalised_value=missed)
        return ValidationFailed(
            reason="expected yes, a request to be reminded later, or a stated reason"
        )

    return _validate


def activity_completion() -> SlotValidator:
    """LS-07. Accepts:
      ``True``                              -> ``{"completed": True}``
      ``{"completed": True, "detail": {...}}``  -> completed, with LS-05 pain/difficulty detail
      ``{"completed": False}``              -> ``{"completed": False}``
      ``{"completed": False, "reason": "<non-empty>"}`` -> not completed, with a stated reason
    Anything else fails — re-asked, then ``NOT_CAPTURED``, never guessed."""

    def _validate(value: SlotValue) -> ValidationResult:
        if value is True:
            done: SlotValue = {"completed": True}
            return ValidationOk(normalised_value=done)
        if isinstance(value, Mapping):
            if value.get("completed") is True:
                detail = value.get("detail")
                if isinstance(detail, Mapping):
                    with_detail: SlotValue = {"completed": True, "detail": dict(detail)}
                    return ValidationOk(normalised_value=with_detail)
                return ValidationOk(normalised_value={"completed": True})
            if value.get("completed") is False:
                reason = value.get("reason")
                if isinstance(reason, str) and reason.strip():
                    not_done: SlotValue = {"completed": False, "reason": reason.strip()}
                    return ValidationOk(normalised_value=not_done)
                return ValidationOk(normalised_value={"completed": False})
        return ValidationFailed(
            reason="expected completed, not completed, or not completed with a stated reason"
        )

    return _validate


def attendance_confirmation() -> SlotValidator:
    """AP-03. Accepts:
      ``True``                    -> ``{"attending": True}``
      ``{"reschedule": True}``    -> ``{"attending": False, "reschedule": True}``
      ``False``                   -> ``{"attending": False, "reschedule": False}``
    Mirrors ``dose_confirmation()``'s taken/defer/reason collapsing, mapped onto
    attend/reschedule/decline."""

    def _validate(value: SlotValue) -> ValidationResult:
        if value is True:
            attending: SlotValue = {"attending": True}
            return ValidationOk(normalised_value=attending)
        if value is False:
            declined: SlotValue = {"attending": False, "reschedule": False}
            return ValidationOk(normalised_value=declined)
        if isinstance(value, Mapping) and value.get("reschedule") is True:
            reschedule: SlotValue = {"attending": False, "reschedule": True}
            return ValidationOk(normalised_value=reschedule)
        return ValidationFailed(reason="expected yes, no, or a request to reschedule")

    return _validate


def one_of(options: Sequence[str]) -> SlotValidator:
    """Accepts a string matching one of ``options``, case-insensitively;
    normalises to the lower-cased form."""
    allowed = {option.lower() for option in options}

    def _validate(value: SlotValue) -> ValidationResult:
        if isinstance(value, str) and value.strip().lower() in allowed:
            return ValidationOk(normalised_value=value.strip().lower())
        return ValidationFailed(reason=f"expected one of {sorted(allowed)}")

    return _validate
