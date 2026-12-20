"""Service-layer exceptions.

Each carries the HTTP status the API layer should map it to, so
``api/errors.py`` needs exactly one handler instead of one per exception type.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from care_api.services.activation import ActivationReadiness


class ServiceError(Exception):
    """Base for every service-layer error. Subclasses set ``status_code``."""

    status_code: int = 400

    def to_detail(self) -> dict[str, Any]:
        return {"message": str(self)}


class NotFoundError(ServiceError):
    status_code = 404


class ConflictError(ServiceError):
    status_code = 409


class ForbiddenError(ServiceError):
    """A role-based denial RLS can't express (e.g. only clinician/nurse may act
    on an alert) — distinct from NotFoundError, which is for a resource that
    doesn't exist or (via RLS) isn't visible to this facility at all."""

    status_code = 403


class UnknownCarePlanComponentError(ServiceError):
    """A ``set_activated_components`` payload named a component the gate doesn't
    understand (ON-02)."""

    status_code = 400


class InvalidProgressWeightsError(ServiceError):
    """A ``set_progress_weights`` payload named a component
    ``reporting.scoring`` doesn't score, or gave a negative weight (PR-01)."""

    status_code = 400


class ConsentAlreadyGrantedError(ConflictError):
    """A grant was requested for a (patient, purpose) that's already granted (ON-04).

    ``services.consent.capture_consent`` checks this before writing, so this is a
    clean, typed rejection — not a translated database error.
    """


class ProgrammeNotDraftError(ConflictError):
    """Only a ``draft`` programme can be activated."""


class ProgrammeNotActiveError(ConflictError):
    """Completion/withdrawal (4.3) is only defined starting from ``active`` —
    a draft, already-completed or already-withdrawn programme has nothing
    left to stop."""


class InvalidRuleVersionError(ServiceError):
    """A rule-version payload is internally inconsistent (ES-01..03): a scope
    kind's ``scope_ref`` requirement isn't met, or ``hot``/``emergency_content_key``
    disagree. Caught here rather than left to the DB CHECK constraint so the
    caller gets a clean, typed 400, not a translated database error.
    """


class AlertNotOpenError(ConflictError):
    """An acknowledgement or escalation step was attempted on an alert that
    isn't ``open`` (ES-06..07) — already acknowledged, actioned or closed."""


class AlertAlreadyClosedError(ConflictError):
    """Closure was attempted twice. Closure is terminal (ES-07)."""


class AlertActionRequiresNoteError(ServiceError):
    """``record_alert_action`` was called with ``action='other'`` and no note.

    Validated in the service (not just the schema) per the phase-4 plan: a
    caller hitting the service function directly (scheduler/notifier, future
    call sites) must get the same guarantee an API client gets from Pydantic.
    """

    status_code = 400


class ActivationBlockedError(ConflictError):
    """ON-06: the programme is not ready to activate.

    Carries the structured :class:`ActivationReadiness` so the caller sees
    exactly what's missing, not just "no".
    """

    def __init__(self, readiness: ActivationReadiness) -> None:
        self.readiness = readiness
        super().__init__("programme is not ready to activate (ON-06)")

    def to_detail(self) -> dict[str, Any]:
        return {"message": str(self), "readiness": self.readiness.model_dump(mode="json")}
