"""VT-06: recording a voice-captured vital reading as an auditable three-state
fact.

Unlike ``dose.py`` (which updates a pre-existing PENDING ``DoseEvent`` row
created by a not-yet-built scheduler), ``VitalReading`` has no pre-created
pending row — it is inserted fresh at record time, closer to
``care_plan.add_vitals_config``'s insert pattern.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

from sqlalchemy.orm import Session

from care_api.db.enums import CaptureState
from care_api.db.models import VitalReading
from care_api.schemas.events import VitalReadingRead
from care_api.services.audit import record_audit_event


def record_vital_reading(
    session: Session,
    *,
    patient_id: uuid.UUID,
    vital: str,
    capture: CaptureState,
    value: Decimal | None,
    confirmed_by_readback: bool,
    reported_at: datetime.datetime,
    call_id: uuid.UUID | None,
    actor_kind: str,
    actor_id: uuid.UUID | None,
) -> VitalReadingRead:
    """VT-06: inserts one ``VitalReading`` row — always, even when ``capture``
    is REFUSED or NOT_CAPTURED (VT-05: a missing vital is never just
    omitted).

    Guards the fact-type invariant defensively: ``capture=VALUE`` requires
    ``value is not None``; REFUSED/NOT_CAPTURED requires ``value is None`` and
    ``confirmed_by_readback is False`` — raises ``ValueError`` on mismatch
    rather than silently persisting a broken three-state fact.
    """
    if capture is CaptureState.VALUE:
        if value is None:
            raise ValueError("capture=VALUE requires a non-None value")
    else:
        if value is not None:
            raise ValueError(f"capture={capture.value} requires value is None")
        if confirmed_by_readback:
            raise ValueError(f"capture={capture.value} requires confirmed_by_readback is False")

    reading = VitalReading(
        patient_id=patient_id,
        vital=vital,
        capture=capture,
        value=value,
        confirmed_by_readback=confirmed_by_readback,
        reported_at=reported_at,
        call_id=call_id,
    )
    session.add(reading)
    session.flush()
    read = VitalReadingRead.model_validate(reading)
    record_audit_event(
        session,
        actor_kind=actor_kind,
        actor_id=actor_id,
        patient_id=patient_id,
        event_type="vital_reading.recorded",
        subject_table="vital_readings",
        subject_id=reading.id,
        after=read.model_dump(mode="json"),
    )
    return read
