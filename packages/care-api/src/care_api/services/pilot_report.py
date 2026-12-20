"""4.4: the pilot instrumentation report — the six pilot objectives, measured
from real data over one reporting window (``docs/prompts.md`` §4.4):

1. call completion rate
2. dose-level adherence
3. time from alert creation to first notification, per severity tier
4. count of manual dashboard writes
5. share of patients with an active consented caregiver summary
6. a reconstruction check on three random patients' full histories

All the arithmetic lives in ``reporting.pilot_metrics`` (pure, no I/O/clock/
randomness — same discipline as ``reporting.scoring``); this module only
fetches the rows RLS already scopes to the actor's facility and hands them
over, mirroring ``services.dashboard``'s own split.

The cohort is every patient with at least one call attempt in the window —
the shadow pilot's own patients, not every patient onboarded to date. This
module's own considered, documented choice (docs/phases.md's pilot is "10
real discharged patients, 5 days," which this cohort definition captures
without a separate roster table).

``resolve_caregiver_for_daily_summary``'s consent gate is small enough to
duplicate here rather than import from ``notifier`` — that package already
depends on ``care-api``, so the reverse import would be this monorepo's first
dependency cycle (same call ``services.patient_notifications`` already made).
"""

from __future__ import annotations

import datetime
import random
import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from care_api.db.enums import AlertSeverity, CallDisposition, ConsentPurpose, ConsentState
from care_api.db.models import Alert, AlertEvent, AuditLog, CallAttempt, Caregiver, Consent
from care_api.schemas.pilot_report import (
    CallCompletionRead,
    CaregiverSummaryCoverageRead,
    DoseAdherenceRead,
    ManualDashboardWritesRead,
    PeriodRead,
    PilotReportRead,
    ReconstructionCheckRead,
    SeverityLatencyRead,
)
from care_api.services.adherence import calculate_adherence
from care_api.services.audit import reconstruct_patient_history
from reporting.pilot_metrics import (
    check_reconstruction,
    compute_rate,
    latency_stats,
    minutes_between,
)

#: Mirrors ``notifier.daily_summary.CATEGORIES`` — see this module's
#: docstring for why it's duplicated rather than imported.
_DAILY_SUMMARY_CATEGORIES = ("medication", "vitals", "symptoms", "appointments")

#: Number of patients the 4.3 reconstruction check is run against — the pilot
#: objective's own "three random patients."
_RECONSTRUCTION_SAMPLE_SIZE = 3


def build_pilot_report(
    session: Session,
    *,
    start: datetime.datetime,
    end: datetime.datetime,
    rng: random.Random | None = None,
) -> PilotReportRead:
    cohort = _cohort_patient_ids(session, start=start, end=end)
    rng = rng if rng is not None else random.Random()

    return PilotReportRead(
        period=PeriodRead(start=start, end=end),
        cohort_patient_count=len(cohort),
        call_completion=_call_completion(session, start=start, end=end),
        dose_adherence=_dose_adherence(session, cohort, start=start, end=end),
        alert_notification_latency=_alert_notification_latency(session, start=start, end=end),
        manual_dashboard_writes=_manual_dashboard_writes(session, start=start, end=end),
        caregiver_summary_coverage=_caregiver_summary_coverage(session, cohort),
        reconstruction_checks=_reconstruction_checks(
            session, cohort, start=start, end=end, rng=rng
        ),
    )


def _cohort_patient_ids(
    session: Session, *, start: datetime.datetime, end: datetime.datetime
) -> list[uuid.UUID]:
    rows = session.execute(
        select(CallAttempt.patient_id.distinct()).where(
            CallAttempt.created_at >= start, CallAttempt.created_at <= end
        )
    ).all()
    return [row[0] for row in rows]


# --------------------------------------------------------------------------- #
# 1. Call completion rate
# --------------------------------------------------------------------------- #


def _call_completion(
    session: Session, *, start: datetime.datetime, end: datetime.datetime
) -> CallCompletionRead:
    rows = session.execute(
        select(CallAttempt.disposition, func.count())
        .where(
            CallAttempt.created_at >= start,
            CallAttempt.created_at <= end,
            CallAttempt.disposition.is_not(None),
        )
        .group_by(CallAttempt.disposition)
    ).all()
    settled = sum(count for _, count in rows)
    completed = sum(
        count for disposition, count in rows if disposition is CallDisposition.COMPLETED
    )
    result = compute_rate(completed, settled)
    return CallCompletionRead(attempted=settled, completed=completed, completion_rate=result.rate)


# --------------------------------------------------------------------------- #
# 2. Dose-level adherence
# --------------------------------------------------------------------------- #


def _dose_adherence(
    session: Session,
    cohort: Sequence[uuid.UUID],
    *,
    start: datetime.datetime,
    end: datetime.datetime,
) -> DoseAdherenceRead:
    scheduled = 0
    taken = 0
    for patient_id in cohort:
        result = calculate_adherence(session, patient_id, start=start, end=end)
        scheduled += result.scheduled
        taken += result.taken
    rate = compute_rate(taken, scheduled)
    return DoseAdherenceRead(scheduled=scheduled, taken=taken, adherence_ratio=rate.rate)


# --------------------------------------------------------------------------- #
# 3. Time from alert creation to first notification, per severity tier
# --------------------------------------------------------------------------- #


def _alert_notification_latency(
    session: Session, *, start: datetime.datetime, end: datetime.datetime
) -> list[SeverityLatencyRead]:
    alerts = (
        session.execute(
            select(Alert).where(Alert.created_at >= start, Alert.created_at <= end)
        )
        .scalars()
        .all()
    )

    results: list[SeverityLatencyRead] = []
    for severity in AlertSeverity:
        tier_alerts = [a for a in alerts if a.severity is severity]
        samples = []
        for alert in tier_alerts:
            first_notified_at = session.execute(
                select(func.min(AlertEvent.occurred_at)).where(
                    AlertEvent.alert_id == alert.id, AlertEvent.kind == "notified"
                )
            ).scalar_one_or_none()
            if first_notified_at is not None:
                samples.append(minutes_between(alert.created_at, first_notified_at))
        stats = latency_stats(samples)
        results.append(
            SeverityLatencyRead(
                severity=severity,
                alert_count=len(tier_alerts),
                notified_count=stats.count,
                mean_minutes=stats.mean_minutes,
                median_minutes=stats.median_minutes,
                min_minutes=stats.min_minutes,
                max_minutes=stats.max_minutes,
            )
        )
    return results


# --------------------------------------------------------------------------- #
# 4. Count of manual dashboard writes
# --------------------------------------------------------------------------- #


def _manual_dashboard_writes(
    session: Session, *, start: datetime.datetime, end: datetime.datetime
) -> ManualDashboardWritesRead:
    rows = session.execute(
        select(AuditLog.event_type, func.count())
        .where(
            AuditLog.occurred_at >= start,
            AuditLog.occurred_at <= end,
            AuditLog.actor_kind == "user",
        )
        .group_by(AuditLog.event_type)
    ).all()
    by_event_type = {event_type: count for event_type, count in rows}
    return ManualDashboardWritesRead(total=sum(by_event_type.values()), by_event_type=by_event_type)


# --------------------------------------------------------------------------- #
# 5. Share of patients with an active consented caregiver summary
# --------------------------------------------------------------------------- #


def _has_active_consented_caregiver_summary(session: Session, patient_id: uuid.UUID) -> bool:
    disclosure = session.execute(
        select(Consent).where(
            Consent.patient_id == patient_id, Consent.purpose == ConsentPurpose.CAREGIVER_DISCLOSURE
        )
    ).scalar_one_or_none()
    if disclosure is None or disclosure.state is not ConsentState.GRANTED:
        return False
    caregivers = (
        session.execute(select(Caregiver).where(Caregiver.patient_id == patient_id)).scalars().all()
    )
    return any(
        set(c.authorised_categories) & set(_DAILY_SUMMARY_CATEGORIES) for c in caregivers
    )


def _caregiver_summary_coverage(
    session: Session, cohort: Sequence[uuid.UUID]
) -> CaregiverSummaryCoverageRead:
    with_summary = sum(1 for p in cohort if _has_active_consented_caregiver_summary(session, p))
    rate = compute_rate(with_summary, len(cohort))
    return CaregiverSummaryCoverageRead(
        total_patients=len(cohort), with_active_consented_summary=with_summary, share=rate.rate
    )


# --------------------------------------------------------------------------- #
# 6. Reconstruction check on three random patients
# --------------------------------------------------------------------------- #


def _reconstruction_checks(
    session: Session,
    cohort: Sequence[uuid.UUID],
    *,
    start: datetime.datetime,
    end: datetime.datetime,
    rng: random.Random,
) -> list[ReconstructionCheckRead]:
    sample_size = min(_RECONSTRUCTION_SAMPLE_SIZE, len(cohort))
    sample = rng.sample(list(cohort), sample_size)

    checks: list[ReconstructionCheckRead] = []
    for patient_id in sample:
        history = reconstruct_patient_history(session, patient_id=patient_id, start=start, end=end)
        result = check_reconstruction([(h.event_type, h.occurred_at) for h in history])
        checks.append(
            ReconstructionCheckRead(
                patient_id=patient_id,
                event_count=result.event_count,
                first_event_at=result.first_event_at,
                last_event_at=result.last_event_at,
                ok=result.ok,
                issues=list(result.issues),
            )
        )
    return checks
