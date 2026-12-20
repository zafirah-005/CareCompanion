"""MD-12/13/14: recording a dose confirmation call's outcome — taken, missed,
or a "remind me later" deferral request.

``defer_dose`` reuses ``dialogue_engine.medication.decide_deferral`` (a pure
function, no I/O) with the schedule's real clinician-set numbers rather than
reimplementing the deferral-eligibility rule here — see care-api's
pyproject.toml for why that dependency exists.
"""

from __future__ import annotations

import datetime
import uuid

from sqlalchemy.orm import Session

from care_api.db.enums import DoseState
from care_api.db.models import DoseEvent, MedicationSchedule
from care_api.schemas.events import DoseEventRead
from care_api.services.audit import record_audit_event
from care_api.services.errors import NotFoundError
from dialogue_engine.medication import DeferralGranted, decide_deferral


def record_dose_taken(
    session: Session,
    dose_event_id: uuid.UUID,
    *,
    confirmed_at: datetime.datetime,
    actor_kind: str,
    actor_id: uuid.UUID | None,
) -> DoseEventRead:
    """MD-12: state=TAKEN, confirmed_at=given timestamp — never computed
    internally (clock-as-parameter). Language-agnostic by construction: the
    already-classified outcome is all this sees; language handling happened
    upstream in dialogue-engine's language-parametrized extraction (2.4)."""
    dose_event = session.get(DoseEvent, dose_event_id)
    if dose_event is None:
        raise NotFoundError(f"dose event {dose_event_id} not found")

    before = DoseEventRead.model_validate(dose_event).model_dump(mode="json")
    dose_event.state = DoseState.TAKEN
    dose_event.confirmed_at = confirmed_at
    session.flush()
    after = DoseEventRead.model_validate(dose_event).model_dump(mode="json")
    record_audit_event(
        session,
        actor_kind=actor_kind,
        actor_id=actor_id,
        patient_id=dose_event.patient_id,
        event_type="dose_event.taken",
        subject_table="dose_events",
        subject_id=dose_event.id,
        before=before,
        after=after,
    )
    return DoseEventRead.model_validate(dose_event)


def record_dose_missed(
    session: Session,
    dose_event_id: uuid.UUID,
    *,
    reason: str,
    actor_kind: str,
    actor_id: uuid.UUID | None,
) -> DoseEventRead:
    """MD-13: state=MISSED, reason=given text. confirmed_at stays None —
    nothing was confirmed."""
    dose_event = session.get(DoseEvent, dose_event_id)
    if dose_event is None:
        raise NotFoundError(f"dose event {dose_event_id} not found")

    before = DoseEventRead.model_validate(dose_event).model_dump(mode="json")
    dose_event.state = DoseState.MISSED
    dose_event.reason = reason
    session.flush()
    after = DoseEventRead.model_validate(dose_event).model_dump(mode="json")
    record_audit_event(
        session,
        actor_kind=actor_kind,
        actor_id=actor_id,
        patient_id=dose_event.patient_id,
        event_type="dose_event.missed",
        subject_table="dose_events",
        subject_id=dose_event.id,
        before=before,
        after=after,
    )
    return DoseEventRead.model_validate(dose_event)


def defer_dose(
    session: Session,
    dose_event_id: uuid.UUID,
    *,
    requested_at: datetime.datetime,
    actor_kind: str,
    actor_id: uuid.UUID | None,
) -> DoseEventRead:
    """MD-14: loads the DoseEvent and its MedicationSchedule, then calls
    dialogue_engine.medication.decide_deferral with the schedule's real
    deferral_window_minutes/max_deferrals and the event's current
    deferral_count — the single source of truth for deferral eligibility.

    Granted -> state=DEFERRED, scheduled_for=new time, deferral_count+=1.
    Refused -> state=MISSED, reason=<the refusal reason>, event_type
    'dose_event.deferral_declined' (distinct from 'dose_event.missed', so an
    audit reader can tell "patient said why" apart from "asked to defer but
    was refused," even though DoseEvent.state is MISSED in both).
    """
    dose_event = session.get(DoseEvent, dose_event_id)
    if dose_event is None:
        raise NotFoundError(f"dose event {dose_event_id} not found")
    schedule = session.get(MedicationSchedule, dose_event.schedule_id)
    if schedule is None:  # pragma: no cover - schedule_id is FK-enforced, never dangling
        raise NotFoundError(f"medication schedule {dose_event.schedule_id} not found")

    decision = decide_deferral(
        requested_at=requested_at,
        scheduled_for=dose_event.scheduled_for,
        deferral_window_minutes=schedule.deferral_window_minutes,
        deferral_count_so_far=dose_event.deferral_count,
        max_deferrals=schedule.max_deferrals,
    )

    before = DoseEventRead.model_validate(dose_event).model_dump(mode="json")
    if isinstance(decision, DeferralGranted):
        dose_event.state = DoseState.DEFERRED
        dose_event.scheduled_for = decision.new_scheduled_for
        dose_event.deferral_count += 1
        event_type = "dose_event.deferred"
    else:
        dose_event.state = DoseState.MISSED
        dose_event.reason = decision.reason
        event_type = "dose_event.deferral_declined"
    session.flush()
    after = DoseEventRead.model_validate(dose_event).model_dump(mode="json")

    record_audit_event(
        session,
        actor_kind=actor_kind,
        actor_id=actor_id,
        patient_id=dose_event.patient_id,
        event_type=event_type,
        subject_table="dose_events",
        subject_id=dose_event.id,
        before=before,
        after=after,
    )
    return DoseEventRead.model_validate(dose_event)
