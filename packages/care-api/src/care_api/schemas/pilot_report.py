"""4.4: read schemas for the shadow-pilot instrumentation report — the six
pilot objectives, measured from real data over one reporting window
(``docs/prompts.md`` §4.4). Nothing here is POSTed by a client.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

from care_api.db.enums import AlertSeverity
from care_api.schemas.common import ORMModel


class PeriodRead(ORMModel):
    start: datetime.datetime
    end: datetime.datetime


class CallCompletionRead(ORMModel):
    """Call completion rate. ``attempted`` counts only *settled* attempts —
    ones with a disposition already recorded (CM-07); an attempt still
    mid-flight when the report ran is neither a success nor a failure, so it
    is excluded rather than guessed either way."""

    attempted: int
    completed: int
    completion_rate: Decimal | None


class DoseAdherenceRead(ORMModel):
    """Dose-level adherence, summed across the pilot cohort for the window —
    reuses ``services.adherence.calculate_adherence`` per patient rather than
    a hand-rolled aggregate query."""

    scheduled: int
    taken: int
    adherence_ratio: Decimal | None


class SeverityLatencyRead(ORMModel):
    """Time from alert creation to first notification, one row per severity
    tier. ``alert_count`` is every alert of this severity created in the
    window; ``latency`` statistics are computed over only the subset that has
    actually been notified at least once by report time — an alert still
    waiting for its first notification has no latency sample yet, which is a
    different fact from "notified instantly"."""

    severity: AlertSeverity
    alert_count: int
    notified_count: int
    mean_minutes: Decimal | None
    median_minutes: Decimal | None
    min_minutes: Decimal | None
    max_minutes: Decimal | None


class ManualDashboardWritesRead(ORMModel):
    """Count of ``audit_log`` rows with ``actor_kind = 'user'`` in the
    window — a human clicking something in the dashboard, as opposed to a
    call, the rules engine, or the notifier writing state on its own."""

    total: int
    by_event_type: dict[str, int]


class CaregiverSummaryCoverageRead(ORMModel):
    """Share of the pilot cohort with an active, consented caregiver daily
    summary: ``caregiver_disclosure`` consent granted AND at least one
    registered caregiver authorised for at least one daily-summary category."""

    total_patients: int
    with_active_consented_summary: int
    share: Decimal | None


class ReconstructionCheckRead(ORMModel):
    """One of the three random patients' reconstruction check (4.3
    hardening, applied to real pilot data): the audit trail replayed for
    this patient over the report window, plus a chronological-order sanity
    check on the result."""

    patient_id: uuid.UUID
    event_count: int
    first_event_at: datetime.datetime | None
    last_event_at: datetime.datetime | None
    ok: bool
    issues: list[str]


class PilotReportRead(ORMModel):
    period: PeriodRead
    #: Distinct patients with at least one call attempt in the window — the
    #: shadow pilot's own cohort, not every patient ever onboarded.
    cohort_patient_count: int
    call_completion: CallCompletionRead
    dose_adherence: DoseAdherenceRead
    alert_notification_latency: list[SeverityLatencyRead]
    manual_dashboard_writes: ManualDashboardWritesRead
    caregiver_summary_coverage: CaregiverSummaryCoverageRead
    reconstruction_checks: list[ReconstructionCheckRead]
