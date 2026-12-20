"""4.3: programme completion and withdrawal.

Both terminal transitions stop scheduling the same way — ``ProgrammeWorkflow``
already returns as soon as ``load_programme_context`` reports a non-``active``
status (scheduler/workflows.py) — so the only thing this module owns is the
state transition itself: who's allowed to make it, and the audit trail it
leaves. Same shape as ``activation.activate_programme``: one guard, one
mutation, one audit_event.
"""

from __future__ import annotations

import datetime
import uuid

from sqlalchemy.orm import Session

from care_api.db.enums import ProgrammeStatus
from care_api.db.models import CareProgramme
from care_api.schemas.care_plan import CareProgrammeRead
from care_api.services.audit import record_audit_event
from care_api.services.errors import NotFoundError, ProgrammeNotActiveError


def complete_programme(
    session: Session, programme_id: uuid.UUID, *, actor_user_id: uuid.UUID | None
) -> CareProgrammeRead:
    """Programme completion (4.3): reached its end date, or a care-team
    instruction. ``actor_user_id`` is ``None`` for the end-date sweep (the
    scheduler's system actor, not a user click) — ``record_audit_event``
    already accepts that for system-originated events (see
    ``notifier.dispatch``'s ``actor_kind="system"`` calls)."""
    return _end_programme(
        session,
        programme_id,
        new_status=ProgrammeStatus.COMPLETED,
        timestamp_field="completed_at",
        event_type="care_programme.completed",
        actor_user_id=actor_user_id,
    )


def withdraw_programme(
    session: Session, programme_id: uuid.UUID, *, actor_user_id: uuid.UUID | None
) -> CareProgrammeRead:
    """Consent withdrawal (4.3): an always-required purpose (voice_contact or
    data_processing) was withdrawn while this programme was active. Called
    from ``services.consent.capture_consent`` — never directly by a router,
    since the *trigger* is always a consent write, not a standalone action."""
    return _end_programme(
        session,
        programme_id,
        new_status=ProgrammeStatus.WITHDRAWN,
        timestamp_field="withdrawn_at",
        event_type="care_programme.withdrawn",
        actor_user_id=actor_user_id,
    )


def _end_programme(
    session: Session,
    programme_id: uuid.UUID,
    *,
    new_status: ProgrammeStatus,
    timestamp_field: str,
    event_type: str,
    actor_user_id: uuid.UUID | None,
) -> CareProgrammeRead:
    programme = session.get(CareProgramme, programme_id)
    if programme is None:
        raise NotFoundError(f"care programme {programme_id} not found")
    if programme.status is not ProgrammeStatus.ACTIVE:
        raise ProgrammeNotActiveError(f"programme is '{programme.status.value}', not 'active'")

    before = CareProgrammeRead.model_validate(programme).model_dump(mode="json")
    programme.status = new_status
    setattr(programme, timestamp_field, datetime.datetime.now(datetime.UTC))
    session.flush()
    after = CareProgrammeRead.model_validate(programme).model_dump(mode="json")

    record_audit_event(
        session,
        actor_kind="user" if actor_user_id is not None else "system",
        actor_id=actor_user_id,
        patient_id=programme.patient_id,
        event_type=event_type,
        subject_table="care_programmes",
        subject_id=programme.id,
        before=before,
        after=after,
    )
    return CareProgrammeRead.model_validate(programme)
