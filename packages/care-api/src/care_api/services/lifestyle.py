"""LS-07: recording a voice-captured activity completion event.

Same always-record discipline as ``services.vitals.record_vital_reading`` —
``ActivityEvent`` has no pre-created pending row, so it is inserted fresh at
record time.
"""

from __future__ import annotations

import datetime
import uuid

from sqlalchemy.orm import Session

from care_api.db.enums import CaptureState
from care_api.db.models import ActivityEvent
from care_api.schemas.events import ActivityEventRead
from care_api.services.audit import record_audit_event


def record_activity_event(
    session: Session,
    *,
    patient_id: uuid.UUID,
    activity_id: uuid.UUID,
    occurred_on: datetime.date,
    completed: bool | None,
    capture: CaptureState,
    detail: dict[str, object],
    call_id: uuid.UUID | None,
    actor_kind: str,
    actor_id: uuid.UUID | None,
) -> ActivityEventRead:
    """LS-07: inserts one ``ActivityEvent`` row, same always-record discipline
    as ``record_vital_reading``. ``detail`` carries LS-05's pain/difficulty
    payload when the ``activity_completion()`` validator's compound shape
    supplied one."""
    event = ActivityEvent(
        patient_id=patient_id,
        activity_id=activity_id,
        occurred_on=occurred_on,
        completed=completed,
        capture=capture,
        detail=detail,
        call_id=call_id,
    )
    session.add(event)
    session.flush()
    read = ActivityEventRead.model_validate(event)
    record_audit_event(
        session,
        actor_kind=actor_kind,
        actor_id=actor_id,
        patient_id=patient_id,
        event_type="activity_event.recorded",
        subject_table="activity_events",
        subject_id=event.id,
        after=read.model_dump(mode="json"),
    )
    return read
