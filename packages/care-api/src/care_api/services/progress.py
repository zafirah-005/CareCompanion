"""PR-01: care-api's I/O boundary for the daily Care Progress score.

Mirrors ``services/fact_snapshot.py``'s own split with ``rules_engine``: this
module reads typed component facts off the database and persists the result;
``reporting.scoring.score_day`` (pure — no I/O, no clock) decides the number.
Materialisation is driven nightly by ``scheduler``'s
``CareProgressNightlyWorkflow``, one calendar day (Asia/Kolkata) at a time —
see that workflow's docstring for why this isn't a bare cron-invoked callable.
"""

from __future__ import annotations

import datetime
import uuid
import zoneinfo
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from care_api.db.enums import CallDisposition, ProgrammeStatus
from care_api.db.models import (
    ActivityEvent,
    CallAttempt,
    CareActivity,
    CareProgramme,
    CareProgressDaily,
)
from care_api.services.adherence import calculate_adherence
from care_api.services.audit import record_audit_event
from care_api.services.errors import (
    InvalidProgressWeightsError,
    NotFoundError,
)
from care_api.services.fact_snapshot import active_patient_ids
from reporting.components import ComponentDayFacts, DailyComponentFacts
from reporting.scoring import DEFAULT_WEIGHTS, InvalidWeightsError, score_day

#: CLAUDE.md: "Store times in UTC; render in Asia/Kolkata." A materialisation
#: day boundary is this fixed operational timezone, same precedent as
#: ``services/adherence.py``.
_RENDER_TZ = zoneinfo.ZoneInfo("Asia/Kolkata")

#: Matches ``scheduler.workflows.ProgrammeInput.purpose``'s default.
DAILY_CHECKIN_PURPOSE = "daily_checkin"


def _day_window(day: datetime.date) -> tuple[datetime.datetime, datetime.datetime]:
    start = datetime.datetime.combine(day, datetime.time.min, tzinfo=_RENDER_TZ)
    return start, start + datetime.timedelta(days=1)


def gather_daily_component_facts(
    session: Session, patient_id: uuid.UUID, programme_id: uuid.UUID, day: datetime.date
) -> DailyComponentFacts:
    start, end = _day_window(day)
    return DailyComponentFacts(
        medication=_medication_day_facts(session, patient_id, start, end),
        check_in=_checkin_day_facts(session, patient_id, start, end),
        activity=_activity_day_facts(session, patient_id, programme_id, "activity", day),
        hydration=_activity_day_facts(session, patient_id, programme_id, "hydration", day),
    )


def _medication_day_facts(
    session: Session, patient_id: uuid.UUID, start: datetime.datetime, end: datetime.datetime
) -> ComponentDayFacts:
    result = calculate_adherence(session, patient_id, start=start, end=end)
    return ComponentDayFacts(scheduled=result.scheduled, completed=result.taken)


def _checkin_day_facts(
    session: Session, patient_id: uuid.UUID, start: datetime.datetime, end: datetime.datetime
) -> ComponentDayFacts:
    """One check-in "slot" per day: CM-07 guarantees a ``CallAttempt`` row
    exists for every attempt (including ones deliberately not placed), so the
    presence of any row this day is what "scheduled" means here; ``completed``
    is whether any of those attempts actually completed."""
    dispositions = (
        session.execute(
            select(CallAttempt.disposition).where(
                CallAttempt.patient_id == patient_id,
                CallAttempt.purpose == DAILY_CHECKIN_PURPOSE,
                CallAttempt.created_at >= start,
                CallAttempt.created_at < end,
            )
        )
        .scalars()
        .all()
    )
    if not dispositions:
        return ComponentDayFacts(scheduled=0, completed=0)
    completed = any(d == CallDisposition.COMPLETED for d in dispositions)
    return ComponentDayFacts(scheduled=1, completed=1 if completed else 0)


def _activity_day_facts(
    session: Session, patient_id: uuid.UUID, programme_id: uuid.UUID, kind: str, day: datetime.date
) -> ComponentDayFacts:
    """ "Scheduled" is the number of times this kind of activity is expected to
    be asked about today — the sum of each configured activity's
    ``times_of_day`` (an activity with no configured times is asked about
    once, not zero times). This module's own considered, documented choice:
    ``ActivityEvent`` has no pre-created pending row to count directly
    (``services/lifestyle.py``), unlike ``DoseEvent``.
    """
    activities = (
        session.execute(
            select(CareActivity).where(
                CareActivity.programme_id == programme_id, CareActivity.kind == kind
            )
        )
        .scalars()
        .all()
    )
    scheduled = sum(len(a.times_of_day) or 1 for a in activities)
    if scheduled == 0:
        return ComponentDayFacts(scheduled=0, completed=0)

    completed = session.execute(
        select(func.count())
        .select_from(ActivityEvent)
        .join(CareActivity, ActivityEvent.activity_id == CareActivity.id)
        .where(
            ActivityEvent.patient_id == patient_id,
            CareActivity.kind == kind,
            ActivityEvent.occurred_on == day,
            ActivityEvent.completed.is_(True),
        )
    ).scalar_one()
    # Clamped so a re-recorded event for the same slot can never push the
    # ratio above 1.
    return ComponentDayFacts(scheduled=scheduled, completed=min(completed, scheduled))


def set_progress_weights(
    session: Session,
    programme_id: uuid.UUID,
    weights: dict[str, float],
    *,
    actor_user_id: uuid.UUID,
) -> CareProgramme:
    """Validated the same way ``reporting.scoring.score_day`` would reject
    them, but *before* materialisation ever runs, so a clinician gets an
    immediate 400 rather than a silently-skipped nightly run."""
    try:
        score_day(
            DailyComponentFacts(
                medication=ComponentDayFacts(0, 0),
                check_in=ComponentDayFacts(0, 0),
                activity=ComponentDayFacts(0, 0),
                hydration=ComponentDayFacts(0, 0),
            ),
            {k: Decimal(str(v)) for k, v in weights.items()},
        )
    except InvalidWeightsError as exc:
        raise InvalidProgressWeightsError(str(exc)) from exc

    programme = session.get(CareProgramme, programme_id)
    if programme is None:
        raise NotFoundError(f"care programme {programme_id} not found")

    before = dict(programme.progress_weights)
    programme.progress_weights = dict(weights)
    session.flush()

    record_audit_event(
        session,
        actor_kind="user",
        actor_id=actor_user_id,
        patient_id=programme.patient_id,
        event_type="care_programme.progress_weights_set",
        subject_table="care_programmes",
        subject_id=programme.id,
        before={"progress_weights": before},
        after={"progress_weights": programme.progress_weights},
    )
    return programme


def _weights_for(programme: CareProgramme) -> dict[str, Decimal]:
    if not programme.progress_weights:
        return dict(DEFAULT_WEIGHTS)
    return {k: Decimal(str(v)) for k, v in programme.progress_weights.items()}


def _active_programme_for(session: Session, patient_id: uuid.UUID) -> CareProgramme | None:
    return (
        session.execute(
            select(CareProgramme).where(
                CareProgramme.patient_id == patient_id,
                CareProgramme.status == ProgrammeStatus.ACTIVE,
            )
        )
        .scalars()
        .first()
    )


def materialise_care_progress_for_patient(
    session: Session, patient_id: uuid.UUID, day: datetime.date, *, now: datetime.datetime
) -> CareProgressDaily | None:
    """Computes and upserts one patient's ``care_progress_daily`` row for
    ``day``. Returns ``None`` — writing nothing — when there's no active
    programme, or when every component had nothing scheduled that day
    (``score_day`` returning ``score=None``): the column is ``NOT NULL``, and
    a fabricated 0 would violate CLAUDE.md's "never guess a missing value".
    """
    programme = _active_programme_for(session, patient_id)
    if programme is None:
        return None

    facts = gather_daily_component_facts(session, patient_id, programme.id, day)
    result = score_day(facts, _weights_for(programme))
    if result.score is None:
        return None

    components_json: dict[str, Any] = {
        name: {
            "ratio": float(component.ratio) if component.ratio is not None else None,
            "weight": float(component.weight),
            "contribution": float(component.contribution),
        }
        for name, component in result.components.items()
    }
    weights_json = {name: float(weight) for name, weight in result.weights_used.items()}

    existing = session.execute(
        select(CareProgressDaily).where(
            CareProgressDaily.patient_id == patient_id, CareProgressDaily.on_date == day
        )
    ).scalar_one_or_none()

    before = _audit_snapshot(existing) if existing is not None else None
    if existing is not None:
        row = existing
        row.score = result.score
        row.components = components_json
        row.weights_used = weights_json
        row.computed_at = now
    else:
        row = CareProgressDaily(
            patient_id=patient_id,
            on_date=day,
            score=result.score,
            components=components_json,
            weights_used=weights_json,
            computed_at=now,
        )
        session.add(row)
    session.flush()

    record_audit_event(
        session,
        actor_kind="system",
        actor_id=None,
        patient_id=patient_id,
        event_type="care_progress_daily.materialised",
        subject_table="care_progress_daily",
        subject_id=row.id,
        before=before,
        after=_audit_snapshot(row),
    )
    return row


def _audit_snapshot(row: CareProgressDaily) -> dict[str, Any]:
    return {
        "on_date": row.on_date.isoformat(),
        "score": float(row.score),
        "components": row.components,
        "weights_used": row.weights_used,
    }


def materialise_care_progress_for_all_active(
    session: Session, day: datetime.date, *, now: datetime.datetime
) -> int:
    """Called once nightly, for "yesterday", by
    ``scheduler.activities.SchedulerActivities.materialise_care_progress``.
    Returns the number of patients a row was actually written for."""
    written = 0
    for patient_id in active_patient_ids(session):
        if materialise_care_progress_for_patient(session, patient_id, day, now=now) is not None:
            written += 1
    return written
