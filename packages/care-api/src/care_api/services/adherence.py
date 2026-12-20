"""MD-15: dose-level adherence for a day, programme-to-date, or any period.

``docs/architecture.md`` specifies only "a count, computable for any window" —
``adherence_ratio = taken / scheduled`` is this module's own considered,
documented choice, not a quoted spec.

Schedule-change-proof by construction: ``DoseEvent.schedule_id`` always points
at whichever ``MedicationSchedule`` was in force when that dose was scheduled
and is never repointed (MD-09), so counting by ``patient_id`` +
``scheduled_for`` window alone — no join to ``medication_schedules`` — already
spans however many schedule rows exist in the window.
"""

from __future__ import annotations

import datetime
import uuid
import zoneinfo
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from care_api.db.enums import DoseState
from care_api.db.models import DoseEvent

#: CLAUDE.md: "Store times in UTC; render in Asia/Kolkata." A day boundary is
#: this fixed operational timezone, not a per-patient setting — Patient has no
#: timezone column, and none is needed while the system operates in India only.
_RENDER_TZ = zoneinfo.ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True)
class AdherenceResult:
    scheduled: int
    taken: int
    missed: int
    pending: int
    deferred: int
    #: None iff scheduled == 0 — nothing to compute, never reported as 0%.
    adherence_ratio: Decimal | None


def calculate_adherence(
    session: Session,
    patient_id: uuid.UUID,
    *,
    start: datetime.datetime,
    end: datetime.datetime,
) -> AdherenceResult:
    """MD-15: counts dose_events by state where patient_id=... and
    scheduled_for in [start, end)."""
    rows = session.execute(
        select(DoseEvent.state, func.count())
        .where(
            DoseEvent.patient_id == patient_id,
            DoseEvent.scheduled_for >= start,
            DoseEvent.scheduled_for < end,
        )
        .group_by(DoseEvent.state)
    ).all()

    counts = {state: 0 for state in DoseState}
    for state, count in rows:
        counts[state] = count

    scheduled = sum(counts.values())
    taken = counts[DoseState.TAKEN]
    ratio = Decimal(taken) / Decimal(scheduled) if scheduled > 0 else None

    return AdherenceResult(
        scheduled=scheduled,
        taken=taken,
        missed=counts[DoseState.MISSED],
        pending=counts[DoseState.PENDING],
        deferred=counts[DoseState.DEFERRED],
        adherence_ratio=ratio,
    )


def adherence_for_day(
    session: Session, patient_id: uuid.UUID, day: datetime.date
) -> AdherenceResult:
    """MD-15: one calendar day in Asia/Kolkata, expressed as a UTC window."""
    start = datetime.datetime.combine(day, datetime.time.min, tzinfo=_RENDER_TZ)
    end = start + datetime.timedelta(days=1)
    return calculate_adherence(session, patient_id, start=start, end=end)


def adherence_programme_to_date(
    session: Session,
    patient_id: uuid.UUID,
    programme_starts_on: datetime.date,
    as_of: datetime.datetime,
) -> AdherenceResult:
    """MD-15: from the programme's start date through ``as_of``."""
    start = datetime.datetime.combine(programme_starts_on, datetime.time.min, tzinfo=_RENDER_TZ)
    return calculate_adherence(session, patient_id, start=start, end=as_of)
