"""Phase 4 §3: dashboard read endpoints — patient list, priority ranking with
stated reasons, and the consolidated patient view.

RLS (migration 0005, via ``get_actor_context``) already scopes every query
below to the acting user's own facility, so nothing here filters by
``facility_id`` explicitly — that absence is itself a smoke test that RLS is
doing its job (see ``tests/api/test_dashboard_api.py``'s cross-facility
test). ``actor`` is still accepted by every public function here (unused
past a documentary ``del``) so the router layer's dependency-injection shape
stays uniform and a future caller that DOES need the identity has an obvious
place to read it from.

Layer 2/3 boundary (CLAUDE.md, plan §5): ``_priority_sort_key`` only orders
alerts the rules engine already decided to raise — an ``ORDER BY``, not a new
evaluation. ``explain_alert`` only describes the stored rule and echoes values already
frozen onto
``alert.fact_snapshot`` at trigger time — it must never re-check a threshold.
Both are pure, DB-free functions so this constraint is independently testable
(``tests/services/test_dashboard.py``).
"""

from __future__ import annotations

import datetime
import uuid
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from care_api.api.deps import ActorContext
from care_api.db.enums import AlertSeverity, AlertState, ProgrammeStatus
from care_api.db.models import (
    Alert,
    AlertEvent,
    CallAttempt,
    CallTurn,
    CareProgramme,
    CareProgressDaily,
    Patient,
    Rule,
    RuleVersion,
    SymptomReport,
    VitalReading,
)
from care_api.schemas.care_plan import (
    AppointmentRead,
    CareActivityRead,
    MedicationRead,
    MedicationScheduleRead,
    VitalsConfigRead,
)
from care_api.schemas.dashboard import (
    AdherenceRead,
    AlertWithReasonRead,
    CallHistoryEntryRead,
    CarePlanRead,
    CareProgressDailyRead,
    DecliningPatientRead,
    MedicationWithSchedulesRead,
    PatientDetailRead,
    PatientSummaryRead,
    PriorityPatientRead,
    ProgressTrendRead,
)
from care_api.schemas.events import (
    AlertEventRead,
    AlertRead,
    CallTurnRead,
    SymptomReportRead,
    VitalReadingRead,
)
from care_api.services.adherence import adherence_programme_to_date
from care_api.services.alert_reason import explain_alert
from care_api.services.appointments import list_upcoming_appointments
from care_api.services.care_plan import (
    list_care_activities_for_patient,
    list_medication_schedules,
    list_medications_for_patient,
    list_vitals_config_for_patient,
)
from care_api.services.errors import NotFoundError
from care_api.services.fact_snapshot import active_patient_ids, build_fact_snapshot
from reporting.trends import compute_trend
from rules_engine.facts import FactSnapshot
from rules_engine.facts import SymptomTrend as EngineSymptomTrend

#: critical > high > medium > info — the only severity ordering this module
#: needs; ES-01..03 already fixed this ranking's meaning at rule-authoring
#: time, this is not a new clinical judgement.
_SEVERITY_RANK: dict[AlertSeverity, int] = {
    AlertSeverity.CRITICAL: 3,
    AlertSeverity.HIGH: 2,
    AlertSeverity.MEDIUM: 1,
    AlertSeverity.INFO: 0,
}

#: A patient with no programme at all (e.g. still draft) has nothing to
#: compute adherence against — this is that "nothing" as an AdherenceRead,
#: not a misleading 0%.
_NO_ADHERENCE_DATA = AdherenceRead(
    scheduled=0, taken=0, missed=0, pending=0, deferred=0, adherence_ratio=None
)


# --------------------------------------------------------------------------- #
# GET /dashboard/patients
# --------------------------------------------------------------------------- #


def list_patient_summaries(
    session: Session, *, actor: ActorContext, now: datetime.datetime
) -> list[PatientSummaryRead]:
    """One row per active patient (``active_patient_ids`` — the same
    definition the rule-preview path already uses).

    Deliberately N+1 per patient: accepted at pilot scale (docs/phases.md:
    on the order of 10 patients per facility). Each per-patient fact already
    has a correct, tested read path (``build_fact_snapshot``,
    ``adherence_programme_to_date``) that this reuses rather than
    re-implementing a hand-rolled aggregate query.
    """
    del actor  # RLS already scopes active_patient_ids/session to the actor's facility
    summaries: list[PatientSummaryRead] = []
    for patient_id in active_patient_ids(session):
        patient = session.get(Patient, patient_id)
        if patient is None:
            # Can't happen under the FK (care_programmes.patient_id ->
            # patients.id) but RLS-hidden rows make "can't happen" worth
            # guarding rather than asserting.
            continue
        facts = build_fact_snapshot(session, patient_id, now=now)
        programme = _active_programme(session, patient_id)
        adherence_ratio = (
            adherence_programme_to_date(
                session, patient_id, programme.starts_on, now
            ).adherence_ratio
            if programme is not None
            else None
        )
        open_count, highest_severity = _open_alert_summary(session, patient_id)
        upcoming = list_upcoming_appointments(session, patient_id, now=now)
        summaries.append(
            PatientSummaryRead(
                patient_id=patient_id,
                full_name=patient.full_name,
                adherence_ratio=adherence_ratio,
                missed_count_7d=facts.adherence.missed_count_7d,
                open_alert_count=open_count,
                highest_open_alert_severity=highest_severity,
                symptom_trend_summary=_symptom_trend_summary(facts),
                next_appointment_at=upcoming[0].scheduled_for if upcoming else None,
            )
        )
    return summaries


def _active_programme(session: Session, patient_id: uuid.UUID) -> CareProgramme | None:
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


def _open_alert_summary(
    session: Session, patient_id: uuid.UUID
) -> tuple[int, AlertSeverity | None]:
    """One small new query per patient (accepted N+1, see
    ``list_patient_summaries``'s docstring): count of non-closed alerts and
    the highest severity among them."""
    rows = session.execute(
        select(Alert.severity, func.count())
        .where(Alert.patient_id == patient_id, Alert.state != AlertState.CLOSED)
        .group_by(Alert.severity)
    ).all()
    if not rows:
        return 0, None
    total = sum(count for _, count in rows)
    highest = max((severity for severity, _ in rows), key=lambda s: _SEVERITY_RANK[s])
    return total, highest


def _symptom_trend_summary(facts: FactSnapshot) -> str | None:
    """A short human string for the patient list, e.g. "breathlessness:
    worsened" — sourced entirely from the already-computed ``FactSnapshot``
    (``build_fact_snapshot``), never a separate query. Worsening symptoms are
    surfaced first (what a care-team member scanning the list most needs to
    notice); ties broken by the longest worsening streak.
    """
    worsening = [
        (name, fact.worsening_day_count)
        for name, fact in facts.symptoms.items()
        if fact.trend == EngineSymptomTrend.WORSENED
    ]
    if worsening:
        name, _ = max(worsening, key=lambda pair: pair[1])
        return f"{name}: worsened"
    new = [name for name, fact in facts.symptoms.items() if fact.trend == EngineSymptomTrend.NEW]
    if new:
        return f"{new[0]}: new"
    return None


# --------------------------------------------------------------------------- #
# GET /dashboard/priority
# --------------------------------------------------------------------------- #


def _priority_sort_key(
    alerts: Sequence[tuple[Alert, str]], *, now: datetime.datetime
) -> tuple[int, int, float, int, float]:
    """Rank one patient's group of non-closed alerts for the priority list.

    Ordering only — severity and ``sla_due_at`` were already decided by the
    rules engine at trigger time (CLAUDE.md's layer 2/3 boundary; plan §5).
    This is the moral equivalent of an ``ORDER BY``, never a re-evaluation of
    whether an alert should exist or how bad it is.

    Returns a tuple such that ``sorted(groups, key=this, reverse=True)``
    yields the most urgent patient first:
    (highest severity rank, any alert SLA-breached, how soon/overdue the
    most urgent breach is, how many open alerts, age of the oldest one).
    """
    highest_rank = max(_SEVERITY_RANK[alert.severity] for alert, _ in alerts)
    minutes_to_breach = [(alert.sla_due_at - now).total_seconds() / 60 for alert, _ in alerts]
    soonest_or_most_overdue = min(minutes_to_breach)
    sla_breached = int(soonest_or_most_overdue < 0)
    open_alert_count = len(alerts)
    oldest_age_minutes = max((now - alert.created_at).total_seconds() / 60 for alert, _ in alerts)
    return (
        highest_rank,
        sla_breached,
        # Smaller minutes-to-breach (sooner, or more overdue) must sort as
        # MORE urgent under reverse=True, i.e. produce a LARGER key — negate.
        -soonest_or_most_overdue,
        open_alert_count,
        oldest_age_minutes,
    )


def list_priority_patients(
    session: Session, *, actor: ActorContext, now: datetime.datetime
) -> list[PriorityPatientRead]:
    """One query joining ``Alert`` -> ``RuleVersion`` -> ``Rule`` -> ``Patient``
    for every non-closed alert (RLS-scoped, per this module's docstring),
    grouped per patient in Python. No N+1, no new ``rules_engine`` call.

    Deviation from the plan's literal signature: this also takes ``now``
    (the plan's sketch omitted it), matching the "pass the clock in" pattern
    every other clock-dependent service function in this codebase already
    follows (``acknowledge_alert``, ``build_fact_snapshot``, ...) — ranking
    by SLA breach/age is meaningless without one, and a bare
    ``datetime.now()`` inside this function would make it untestable and
    inconsistent with CLAUDE.md's "pass the clock in" rule for anything
    alert/rule adjacent.
    """
    del actor  # RLS already scopes this Alert/Patient join to the actor's facility
    rows = session.execute(
        select(Alert, Rule.key, Patient.full_name, RuleVersion.condition)
        .join(RuleVersion, RuleVersion.id == Alert.rule_version_id)
        .join(Rule, Rule.id == RuleVersion.rule_id)
        .join(Patient, Patient.id == Alert.patient_id)
        .where(Alert.state != AlertState.CLOSED)
    ).all()

    grouped: dict[uuid.UUID, list[tuple[Alert, str]]] = {}
    names: dict[uuid.UUID, str] = {}
    plain_reasons: dict[uuid.UUID, str] = {}
    for alert, rule_key, full_name, condition in rows:
        grouped.setdefault(alert.patient_id, []).append((alert, rule_key))
        names[alert.patient_id] = full_name
        plain_reasons[alert.id] = f"{rule_key}: " + explain_alert(
            rule_key=rule_key, condition=condition, fact_snapshot=alert.fact_snapshot
        )

    ranked = sorted(
        grouped.items(), key=lambda item: _priority_sort_key(item[1], now=now), reverse=True
    )

    results: list[PriorityPatientRead] = []
    for rank, (patient_id, alerts) in enumerate(ranked, start=1):
        alerts_sorted = sorted(
            alerts,
            key=lambda pair: (_SEVERITY_RANK[pair[0].severity], pair[0].sla_due_at),
            reverse=True,
        )
        oldest_created = min(alert.created_at for alert, _ in alerts)
        results.append(
            PriorityPatientRead(
                patient_id=patient_id,
                full_name=names[patient_id],
                rank=rank,
                reasons=[plain_reasons[alert.id] for alert, _ in alerts_sorted],
                highest_severity=alerts_sorted[0][0].severity,
                open_alert_count=len(alerts),
                oldest_open_alert_age_minutes=int((now - oldest_created).total_seconds() // 60),
            )
        )
    return results


# --------------------------------------------------------------------------- #
# GET /dashboard/patients/{patient_id}
# --------------------------------------------------------------------------- #


def get_patient_detail(
    session: Session, *, actor: ActorContext, patient_id: uuid.UUID, now: datetime.datetime
) -> PatientDetailRead:
    """One composed payload for the consolidated patient view — avoids a
    request waterfall before the page is useful.

    ``session.get(Patient, patient_id)`` returning ``None`` is the correct,
    information-hiding-safe 404 for a cross-facility id: RLS already made the
    row invisible, so there's nothing to distinguish "doesn't exist" from
    "exists in another facility" — and nothing should.
    """
    del actor
    patient = session.get(Patient, patient_id)
    if patient is None:
        raise NotFoundError(f"patient {patient_id} not found")

    upcoming = list_upcoming_appointments(session, patient_id, now=now)
    programme = _active_programme(session, patient_id)
    adherence_result = (
        adherence_programme_to_date(session, patient_id, programme.starts_on, now)
        if programme is not None
        else None
    )

    return PatientDetailRead(
        patient_id=patient.id,
        full_name=patient.full_name,
        preferred_language=patient.preferred_language,
        diagnosis=patient.diagnosis,
        discharged_on=patient.discharged_on,
        care_plan=_care_plan(session, patient_id),
        call_history=_call_history(session, patient_id),
        symptom_timeline=[
            SymptomReportRead.model_validate(s)
            for s in session.execute(
                select(SymptomReport)
                .where(SymptomReport.patient_id == patient_id)
                .order_by(SymptomReport.reported_on)
            )
            .scalars()
            .all()
        ],
        vitals=[
            VitalReadingRead.model_validate(v)
            for v in session.execute(
                select(VitalReading)
                .where(VitalReading.patient_id == patient_id)
                .order_by(VitalReading.reported_at)
            )
            .scalars()
            .all()
        ],
        adherence=(
            AdherenceRead.model_validate(adherence_result)
            if adherence_result is not None
            else _NO_ADHERENCE_DATA
        ),
        alerts=_alerts_with_reasons(session, patient_id),
        upcoming_appointments=[AppointmentRead.model_validate(a) for a in upcoming],
    )


def _care_plan(session: Session, patient_id: uuid.UUID) -> CarePlanRead:
    medications = list_medications_for_patient(session, patient_id)
    medications_with_schedules = [
        MedicationWithSchedulesRead(
            medication=MedicationRead.model_validate(medication),
            schedules=[
                MedicationScheduleRead.model_validate(s)
                for s in list_medication_schedules(session, medication.id)
            ],
        )
        for medication in medications
    ]
    return CarePlanRead(
        medications=medications_with_schedules,
        care_activities=[
            CareActivityRead.model_validate(a)
            for a in list_care_activities_for_patient(session, patient_id)
        ],
        vitals_config=[
            VitalsConfigRead.model_validate(v)
            for v in list_vitals_config_for_patient(session, patient_id)
        ],
    )


def _call_history(session: Session, patient_id: uuid.UUID) -> list[CallHistoryEntryRead]:
    calls = (
        session.execute(
            select(CallAttempt)
            .where(CallAttempt.patient_id == patient_id)
            .order_by(CallAttempt.created_at.desc())
        )
        .scalars()
        .all()
    )
    entries: list[CallHistoryEntryRead] = []
    for call in calls:
        turns = (
            session.execute(
                select(CallTurn).where(CallTurn.call_id == call.id).order_by(CallTurn.sequence)
            )
            .scalars()
            .all()
        )
        entries.append(
            CallHistoryEntryRead(
                id=call.id,
                purpose=call.purpose,
                disposition=call.disposition,
                started_at=call.started_at,
                ended_at=call.ended_at,
                language_used=call.language_used,
                turns=[CallTurnRead.model_validate(t) for t in turns],
            )
        )
    return entries


# --------------------------------------------------------------------------- #
# PR-01: GET /dashboard/patients/{patient_id}/progress, GET /dashboard/decline-review
# --------------------------------------------------------------------------- #


def get_patient_progress(
    session: Session,
    *,
    actor: ActorContext,
    patient_id: uuid.UUID,
    now: datetime.datetime,
    days: int = 30,
) -> ProgressTrendRead:
    """The 7-day trend view and 30-day recovery journey: whatever
    ``care_progress_daily`` rows the nightly materialisation has already
    written, plus the trend computed over them by ``reporting.trends
    .compute_trend`` (pure) — this function does no scoring of its own."""
    del actor
    patient = session.get(Patient, patient_id)
    if patient is None:
        raise NotFoundError(f"patient {patient_id} not found")

    rows = (
        session.execute(
            select(CareProgressDaily)
            .where(CareProgressDaily.patient_id == patient_id)
            .order_by(CareProgressDaily.on_date.desc())
            .limit(days)
        )
        .scalars()
        .all()
    )
    oldest_first = list(reversed(rows))
    scores = [(row.on_date, row.score) for row in oldest_first]
    trend_7d = compute_trend(scores, window_days=7)
    trend_30d = compute_trend(scores, window_days=days)

    return ProgressTrendRead(
        daily=[CareProgressDailyRead.model_validate(row) for row in oldest_first],
        latest_score=scores[-1][1] if scores else None,
        trend_7d=trend_7d.delta,
        trend_30d=trend_30d.delta,
    )


def list_declining_patients(
    session: Session, *, actor: ActorContext, now: datetime.datetime
) -> list[DecliningPatientRead]:
    """Active patients ordered by 7-day trend ascending (most declining
    first) — reuses ``build_fact_snapshot``'s already-computed
    ``progress`` fact (same N+1-per-patient posture ``list_patient_summaries``
    already accepts) rather than re-reading ``care_progress_daily`` itself.
    A SORT for clinical review, never a new alert evaluation — see
    ``DecliningPatientRead``'s docstring.
    """
    del actor
    rows: list[DecliningPatientRead] = []
    for patient_id in active_patient_ids(session):
        patient = session.get(Patient, patient_id)
        if patient is None:
            continue
        progress = build_fact_snapshot(session, patient_id, now=now).progress
        rows.append(
            DecliningPatientRead(
                patient_id=patient_id,
                full_name=patient.full_name,
                latest_score=_as_decimal(progress.latest_score),
                trend_7d=_as_decimal(progress.trend_7d),
                trend_30d=_as_decimal(progress.trend_30d),
            )
        )

    # No 7-day data sorts last — "nothing to compare" is not "most declining".
    def _sort_key(row: DecliningPatientRead) -> tuple[bool, Decimal]:
        return (row.trend_7d is None, row.trend_7d if row.trend_7d is not None else Decimal(0))

    rows.sort(key=_sort_key)
    return rows


def _as_decimal(value: float | None) -> Decimal | None:
    return Decimal(str(value)) if value is not None else None


def list_patient_alerts(session: Session, patient_id: uuid.UUID) -> list[AlertWithReasonRead]:
    """Every alert on this patient, newest first, each with the rule that fired
    and why in plain words. 404 if the patient is not visible to the actor."""
    if session.get(Patient, patient_id) is None:
        raise NotFoundError(f"patient {patient_id} not found")
    return _alerts_with_reasons(session, patient_id)


def _alerts_with_reasons(session: Session, patient_id: uuid.UUID) -> list[AlertWithReasonRead]:
    rows = session.execute(
        select(Alert, Rule.key, RuleVersion.condition)
        .join(RuleVersion, RuleVersion.id == Alert.rule_version_id)
        .join(Rule, Rule.id == RuleVersion.rule_id)
        .where(Alert.patient_id == patient_id)
        .order_by(Alert.created_at.desc())
    ).all()

    results: list[AlertWithReasonRead] = []
    for alert, rule_key, condition in rows:
        events = (
            session.execute(
                select(AlertEvent)
                .where(AlertEvent.alert_id == alert.id)
                .order_by(AlertEvent.occurred_at)
            )
            .scalars()
            .all()
        )
        base = AlertRead.model_validate(alert).model_dump()
        results.append(
            AlertWithReasonRead(
                **base,
                rule_key=rule_key,
                reason=explain_alert(
                    rule_key=rule_key, condition=condition, fact_snapshot=alert.fact_snapshot
                ),
                events=[AlertEventRead.model_validate(e) for e in events],
            )
        )
    return results
