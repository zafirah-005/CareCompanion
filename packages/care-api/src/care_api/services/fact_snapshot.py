"""Build a ``rules_engine.FactSnapshot`` from current DB state for a patient.

Nothing else in the codebase does this generally: the two existing
``FactSnapshot`` construction sites (``scheduler.activities.escalate_contact_failure``,
``voice-runner/hot_rules.py``) each populate exactly one fact category for one
specific live event, never a full "snapshot this patient as of now." The rule
builder's preview needs exactly that, so it lives here as care-api's own
read-only projection: typed DB state in, no I/O side effects, no decisions —
the same boundary ``services.rules.evaluate_rules`` already respects. Pass the
clock in; never call ``datetime.now()`` here (CLAUDE.md).

``scheduler`` depends on ``care-api`` (not the reverse), so the consecutive-
call-failure logic in ``scheduler.contact_facts`` is mirrored here by value,
not imported — the same convention ``rules_engine``/``dialogue_engine`` already
use for ``CaptureState``/``SymptomTrend``.
"""

from __future__ import annotations

import datetime
import uuid
import zoneinfo
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from care_api.db.enums import CallDisposition, DoseState, ProgrammeStatus
from care_api.db.enums import CaptureState as DbCaptureState
from care_api.db.enums import SymptomTrend as DbSymptomTrend
from care_api.db.models import (
    CallAttempt,
    CareProgramme,
    CareProgressDaily,
    DoseEvent,
    SymptomReport,
    VitalReading,
)
from reporting.trends import compute_trend
from rules_engine.facts import (
    AdherenceFact,
    ContactFact,
    FactSnapshot,
    ProgressFact,
    SymptomFact,
    VitalFact,
    WindowedVital,
)
from rules_engine.facts import CaptureState as EngineCaptureState
from rules_engine.facts import SymptomTrend as EngineSymptomTrend

#: PR-01: how many trailing days of ``care_progress_daily`` to read — enough
#: to cover the longer (30-day) trend window in one query.
_PROGRESS_WINDOW_DAYS = 30

#: CLAUDE.md: "Store times in UTC; render in Asia/Kolkata."
_RENDER_TZ = zoneinfo.ZoneInfo("Asia/Kolkata")

#: Vitals get a single fixed trailing window for window_min/max/avg/count —
#: this module's own considered, documented choice (mirrors services/adherence.py's
#: own precedent), not configurable per-rule in this pass.
_VITAL_WINDOW_DAYS = 7

#: Mirrors scheduler.contact_facts._FAILURE by value — a "failure" for this
#: fact's purpose is a reachability failure only.
_CONTACT_FAILURE = frozenset(
    {
        CallDisposition.NO_ANSWER,
        CallDisposition.BUSY,
        CallDisposition.UNREACHABLE,
        CallDisposition.DISCONNECTED,
    }
)


def active_patient_ids(session: Session) -> list[uuid.UUID]:
    """Patients with an ACTIVE care programme — the only ones preview considers,
    since draft/paused/completed/withdrawn patients aren't being called and
    "would this fire" isn't meaningful for them."""
    rows = session.execute(
        select(CareProgramme.patient_id).where(CareProgramme.status == ProgrammeStatus.ACTIVE)
    ).all()
    return [row[0] for row in rows]


def build_fact_snapshot(
    session: Session,
    patient_id: uuid.UUID,
    *,
    now: datetime.datetime,
    symptoms_from_call_id: uuid.UUID | None = None,
) -> FactSnapshot:
    """``symptoms_from_call_id``: include only symptoms answered on that call
    (their trend and worsening count still use the full history), so a stale
    answer from an earlier call is never treated as today's."""
    return FactSnapshot(
        patient_id=patient_id,
        cohort_ids=frozenset(),  # no cohort-membership table exists yet
        as_of=now,
        symptoms=_symptoms(session, patient_id, only_call_id=symptoms_from_call_id),
        vitals=_vitals(session, patient_id, now=now),
        adherence=_adherence(session, patient_id, now=now),
        contact=_contact(session, patient_id),
        progress=_progress(session, patient_id, now=now),
    )


def _symptoms(
    session: Session, patient_id: uuid.UUID, *, only_call_id: uuid.UUID | None = None
) -> dict[str, SymptomFact]:
    keys_query = select(SymptomReport.symptom).where(SymptomReport.patient_id == patient_id)
    if only_call_id is not None:
        keys_query = keys_query.where(SymptomReport.call_id == only_call_id)
    keys = session.execute(keys_query.distinct()).scalars().all()

    facts: dict[str, SymptomFact] = {}
    for key in keys:
        reports = (
            session.execute(
                select(SymptomReport)
                .where(SymptomReport.patient_id == patient_id, SymptomReport.symptom == key)
                .order_by(SymptomReport.reported_on.desc(), SymptomReport.created_at.desc())
            )
            .scalars()
            .all()
        )
        if not reports:
            continue
        latest = reports[0]
        worsening_day_count = 0
        for report in reports:
            if report.trend != DbSymptomTrend.WORSENED:
                break
            worsening_day_count += 1
        facts[key] = SymptomFact(
            capture=EngineCaptureState(latest.capture.value),
            severity=latest.severity,
            trend=EngineSymptomTrend(latest.trend.value),
            worsening_day_count=worsening_day_count,
        )
    return facts


def _vitals(
    session: Session, patient_id: uuid.UUID, *, now: datetime.datetime
) -> dict[str, VitalFact]:
    keys = (
        session.execute(
            select(VitalReading.vital).where(VitalReading.patient_id == patient_id).distinct()
        )
        .scalars()
        .all()
    )

    window_start = now - datetime.timedelta(days=_VITAL_WINDOW_DAYS)

    facts: dict[str, VitalFact] = {}
    for key in keys:
        latest = (
            session.execute(
                select(VitalReading)
                .where(VitalReading.patient_id == patient_id, VitalReading.vital == key)
                .order_by(VitalReading.reported_at.desc())
                .limit(1)
            )
            .scalars()
            .one()
        )
        agg = session.execute(
            select(
                func.min(VitalReading.value),
                func.max(VitalReading.value),
                func.avg(VitalReading.value),
                func.count(VitalReading.value),
            ).where(
                VitalReading.patient_id == patient_id,
                VitalReading.vital == key,
                VitalReading.capture == DbCaptureState.VALUE,
                VitalReading.reported_at >= window_start,
                VitalReading.reported_at < now,
            )
        ).one()
        vmin, vmax, vavg, vcount = agg
        facts[key] = VitalFact(
            capture=EngineCaptureState(latest.capture.value),
            latest_value=float(latest.value) if latest.value is not None else None,
            window=WindowedVital(
                min=float(vmin) if vmin is not None else None,
                max=float(vmax) if vmax is not None else None,
                avg=float(vavg) if vavg is not None else None,
                count=vcount or 0,
            ),
        )
    return facts


def _adherence(session: Session, patient_id: uuid.UUID, *, now: datetime.datetime) -> AdherenceFact:
    def _missed_count(*, since: datetime.datetime) -> int:
        return session.execute(
            select(func.count()).where(
                DoseEvent.patient_id == patient_id,
                DoseEvent.state == DoseState.MISSED,
                DoseEvent.scheduled_for >= since,
                DoseEvent.scheduled_for < now,
            )
        ).scalar_one()

    events = (
        session.execute(
            select(DoseEvent.state)
            .where(DoseEvent.patient_id == patient_id, DoseEvent.scheduled_for < now)
            .order_by(DoseEvent.scheduled_for.desc())
            .limit(60)
        )
        .scalars()
        .all()
    )
    taken_streak_days = 0
    for state in events:
        if state != DoseState.TAKEN:
            break
        taken_streak_days += 1

    return AdherenceFact(
        taken_streak_days=taken_streak_days,
        missed_count_7d=_missed_count(since=now - datetime.timedelta(days=7)),
        missed_count_30d=_missed_count(since=now - datetime.timedelta(days=30)),
    )


def _contact(session: Session, patient_id: uuid.UUID) -> ContactFact:
    dispositions = (
        session.execute(
            select(CallAttempt.disposition)
            .where(CallAttempt.patient_id == patient_id, CallAttempt.disposition.is_not(None))
            .order_by(CallAttempt.created_at.desc())
            .limit(50)
        )
        .scalars()
        .all()
    )
    # The query already excludes NULLs; this narrows the type for mypy only.
    present = [disposition for disposition in dispositions if disposition is not None]
    return ContactFact(consecutive_failures=_count_consecutive_failures(present))


def _progress(session: Session, patient_id: uuid.UUID, *, now: datetime.datetime) -> ProgressFact:
    """PR-01: reads whatever ``care_progress_daily`` rows the nightly
    materialisation has already written and hands them to
    ``reporting.trends.compute_trend`` (pure) — this function does no
    scoring of its own. No rows yet (materialisation hasn't run, or the
    patient has no active programme) is the honest "no data" answer, same
    as every other fact here: ``ProgressFact(None, None, None)``, never a
    guessed 0.
    """
    rows = (
        session.execute(
            select(CareProgressDaily)
            .where(CareProgressDaily.patient_id == patient_id, CareProgressDaily.computed_at <= now)
            .order_by(CareProgressDaily.on_date.desc())
            .limit(_PROGRESS_WINDOW_DAYS)
        )
        .scalars()
        .all()
    )
    if not rows:
        return ProgressFact(None, None, None)

    scores_oldest_first = [(row.on_date, row.score) for row in reversed(rows)]
    trend_7d = compute_trend(scores_oldest_first, window_days=7)
    trend_30d = compute_trend(scores_oldest_first, window_days=_PROGRESS_WINDOW_DAYS)
    return ProgressFact(
        latest_score=float(scores_oldest_first[-1][1]),
        trend_7d=float(trend_7d.delta) if trend_7d.delta is not None else None,
        trend_30d=float(trend_30d.delta) if trend_30d.delta is not None else None,
    )


def _count_consecutive_failures(dispositions_most_recent_first: Sequence[CallDisposition]) -> int:
    count = 0
    for disposition in dispositions_most_recent_first:
        if disposition not in _CONTACT_FAILURE:
            break
        count += 1
    return count


def fact_snapshot_to_json(facts: FactSnapshot) -> dict[str, object]:
    """A frozen ``FactSnapshot`` (a plain dataclass of dataclasses/enums), as
    JSON — a direct, lossless dump, not a summary. Shared by alert persistence
    (ES-05) and the rule builder's preview echo."""
    return {
        "as_of": facts.as_of.isoformat(),
        "symptoms": {
            name: {
                "capture": s.capture.value,
                "severity": s.severity,
                "trend": s.trend.value,
                "worsening_day_count": s.worsening_day_count,
            }
            for name, s in facts.symptoms.items()
        },
        "vitals": {
            name: {
                "capture": v.capture.value,
                "latest_value": v.latest_value,
                "window": {
                    "min": v.window.min,
                    "max": v.window.max,
                    "avg": v.window.avg,
                    "count": v.window.count,
                },
            }
            for name, v in facts.vitals.items()
        },
        "adherence": {
            "taken_streak_days": facts.adherence.taken_streak_days,
            "missed_count_7d": facts.adherence.missed_count_7d,
            "missed_count_30d": facts.adherence.missed_count_30d,
        },
        "contact": {"consecutive_failures": facts.contact.consecutive_failures},
        "progress": {
            "latest_score": facts.progress.latest_score,
            "trend_7d": facts.progress.trend_7d,
            "trend_30d": facts.progress.trend_30d,
        },
    }
