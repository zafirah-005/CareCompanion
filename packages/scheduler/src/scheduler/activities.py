"""The I/O half of scheduling: everything a workflow needs that touches the
database, the call placer, or notifier. Every activity is a thin wrapper —
the actual decisions (whether to proceed, retry or escalate) are made by the
pure functions in ``gating``/``retry`` and handed to these only as the
disposition/action to record or act on.

Registered on a :class:`temporalio.worker.Worker` as bound methods of one
:class:`SchedulerActivities` instance (see ``worker.py``) — the standard
Temporal pattern for activities that need shared dependencies (a session
factory, a call placer) without smuggling them through activity arguments.

All activity signatures use ``str`` for UUIDs and ISO-8601 for datetimes —
Temporal's default data converter round-trips these safely across the
sandbox boundary; ``uuid.UUID``/``datetime`` are not guaranteed to.
"""

from __future__ import annotations

import datetime
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from temporalio import activity

from care_api.db.enums import (
    AlertSeverity,
    AlertState,
    CallDirection,
    CallDisposition,
    ConsentPurpose,
    ConsentState,
    LanguageCode,
    ProgrammeStatus,
)
from care_api.db.models import Alert, CallAttempt, CareProgramme, Consent, Patient
from care_api.schemas.events import CallAttemptRead
from care_api.services import alerts as alerts_service
from care_api.services.audit import record_audit_event
from care_api.services.errors import ProgrammeNotActiveError
from care_api.services.lifecycle import complete_programme
from care_api.services.progress import materialise_care_progress_for_all_active
from care_api.services.rules import evaluate_rules
from notifier.channels import DEFAULT_CHANNELS, DeliveryChannel
from notifier.dispatch import dispatch_alert
from notifier.dispatch import (
    dispatch_daily_summaries_for_all_active as notifier_dispatch_daily_summaries,
)
from notifier.dispatch import run_escalation_sweep as notifier_run_escalation_sweep
from rules_engine.facts import ContactFact, FactSnapshot
from scheduler.call_placer import CallPlacer, StubCallPlacer
from scheduler.contact_facts import count_consecutive_failures

#: Dispositions that represent an actual dial — skipped attempts (DND,
#: deferred, no consent) never tried to reach the patient, so they're
#: excluded from the reachability streak entirely, not treated as failures.
_DIALLED_DISPOSITIONS = (
    CallDisposition.COMPLETED,
    CallDisposition.PARTIAL,
    CallDisposition.NO_ANSWER,
    CallDisposition.BUSY,
    CallDisposition.UNREACHABLE,
    CallDisposition.WRONG_PERSON,
    CallDisposition.DECLINED,
    CallDisposition.DISCONNECTED,
)


class ProgrammeNotFoundError(Exception):
    pass


@dataclass(frozen=True)
class ProgrammeContext:
    programme_status: str
    call_config: dict[str, Any]
    patient_id: str
    phone_e164: str
    preferred_language: str
    voice_contact_consented: bool
    data_processing_consented: bool


@dataclass(frozen=True)
class PlaceCallInput:
    patient_id: str
    programme_id: str
    purpose: str
    attempt_number: int
    phone_e164: str
    language: str


@dataclass(frozen=True)
class CallResult:
    call_attempt_id: str
    disposition: str


@dataclass(frozen=True)
class RecordSkippedInput:
    patient_id: str
    programme_id: str
    purpose: str
    attempt_number: int
    disposition: str
    note: str | None = None


@dataclass(frozen=True)
class EscalateContactFailureInput:
    patient_id: str
    programme_id: str
    consecutive_failures: int
    last_call_attempt_id: str | None
    now_iso: str


@dataclass(frozen=True)
class SafetyCriticalDeferralInput:
    patient_id: str
    now_iso: str


@dataclass(frozen=True)
class MaterialiseCareProgressInput:
    #: The calendar day (Asia/Kolkata) to score — "yesterday" as the workflow
    #: computes it, so the full day's dose/check-in/activity data has already
    #: landed.
    day_iso: str
    now_iso: str


class SchedulerActivities:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        call_placer: CallPlacer | None = None,
        channels: dict[str, DeliveryChannel] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._call_placer: CallPlacer = call_placer or StubCallPlacer()
        self._channels: dict[str, DeliveryChannel] = (
            channels if channels is not None else dict(DEFAULT_CHANNELS)
        )

    @activity.defn
    def load_programme_context(self, programme_id: str) -> ProgrammeContext:
        with self._session_factory() as session:
            programme = session.get(CareProgramme, uuid.UUID(programme_id))
            if programme is None:
                raise ProgrammeNotFoundError(f"programme {programme_id} not found")
            patient = session.get(Patient, programme.patient_id)
            assert patient is not None, "programme.patient_id has no FK-orphaned rows"

            granted = set(
                session.execute(
                    select(Consent.purpose).where(
                        Consent.patient_id == patient.id,
                        Consent.purpose.in_(
                            (ConsentPurpose.VOICE_CONTACT, ConsentPurpose.DATA_PROCESSING)
                        ),
                        Consent.state == ConsentState.GRANTED,
                    )
                ).scalars()
            )

            return ProgrammeContext(
                programme_status=programme.status.value,
                call_config=dict(programme.call_config),
                patient_id=str(patient.id),
                phone_e164=patient.phone_e164,
                preferred_language=patient.preferred_language.value,
                voice_contact_consented=ConsentPurpose.VOICE_CONTACT in granted,
                data_processing_consented=ConsentPurpose.DATA_PROCESSING in granted,
            )

    @activity.defn
    def check_safety_critical(self, patient_id: str) -> bool:
        """A contact is safety-critical when the patient has an OPEN critical
        alert — the one condition CLAUDE.md and the 3.3 brief require a
        deferral request to never suppress."""
        with self._session_factory() as session:
            row = session.execute(
                select(Alert.id)
                .where(
                    Alert.patient_id == uuid.UUID(patient_id),
                    Alert.state == AlertState.OPEN,
                    Alert.severity == AlertSeverity.CRITICAL,
                )
                .limit(1)
            ).first()
            return row is not None

    @activity.defn
    def place_call(self, input: PlaceCallInput) -> CallResult:
        outcome = self._call_placer.place_call(
            to_number=input.phone_e164,
            purpose=input.purpose,
            language=LanguageCode(input.language),
        )
        now = datetime.datetime.now(datetime.UTC)
        with self._session_factory() as session:
            call = CallAttempt(
                patient_id=uuid.UUID(input.patient_id),
                programme_id=uuid.UUID(input.programme_id),
                direction=CallDirection.OUTBOUND,
                purpose=input.purpose,
                attempt_number=input.attempt_number,
                carrier_call_id=outcome.carrier_call_id,
                disposition=outcome.disposition,
                answered_by_patient=outcome.answered_by_patient,
                language_used=outcome.language_used,
                started_at=now,
                ended_at=now,
            )
            session.add(call)
            session.flush()
            _audit_call_attempt(session, call, event_type="call_attempt.placed")
            session.commit()
            return CallResult(call_attempt_id=str(call.id), disposition=outcome.disposition.value)

    @activity.defn
    def record_skipped_attempt(self, input: RecordSkippedInput) -> CallResult:
        """CM-07: a call the gate decided not to place still gets a row —
        never silently skipped."""
        disposition = CallDisposition(input.disposition)
        with self._session_factory() as session:
            call = CallAttempt(
                patient_id=uuid.UUID(input.patient_id),
                programme_id=uuid.UUID(input.programme_id),
                direction=CallDirection.OUTBOUND,
                purpose=input.purpose,
                attempt_number=input.attempt_number,
                disposition=disposition,
            )
            session.add(call)
            session.flush()
            _audit_call_attempt(session, call, event_type="call_attempt.skipped")
            session.commit()
            return CallResult(call_attempt_id=str(call.id), disposition=disposition.value)

    @activity.defn
    def note_safety_critical_deferral(self, input: SafetyCriticalDeferralInput) -> int:
        """Routes a suppressed-but-safety-critical contact to the care team by
        writing it into the open critical alert's own event stream, where the
        care team already watches for exactly this kind of decision point."""
        with self._session_factory() as session:
            open_critical = (
                session.execute(
                    select(Alert.id).where(
                        Alert.patient_id == uuid.UUID(input.patient_id),
                        Alert.state == AlertState.OPEN,
                        Alert.severity == AlertSeverity.CRITICAL,
                    )
                )
                .scalars()
                .all()
            )
            for alert_id in open_critical:
                alerts_service.add_alert_event(
                    session,
                    alert_id=alert_id,
                    kind="contact_deferred_safety_critical",
                    note=(
                        "patient requested no call now; safety-critical contact "
                        "routed to the care team for a decision"
                    ),
                )
            session.commit()
            return len(open_critical)

    @activity.defn
    def compute_consecutive_failures(self, patient_id: str) -> int:
        with self._session_factory() as session:
            rows = (
                session.execute(
                    select(CallAttempt.disposition)
                    .where(
                        CallAttempt.patient_id == uuid.UUID(patient_id),
                        CallAttempt.disposition.in_(_DIALLED_DISPOSITIONS),
                    )
                    .order_by(CallAttempt.created_at.desc())
                    .limit(50)
                )
                .scalars()
                .all()
            )
            # The query filters to `_DIALLED_DISPOSITIONS`, so every row is
            # non-None; mypy only sees the column's nullable declared type.
            dispositions = [d for d in rows if d is not None]
            return count_consecutive_failures(dispositions)

    @activity.defn
    def escalate_contact_failure(self, input: EscalateContactFailureInput) -> int:
        """Attempts are exhausted. This does NOT decide severity or pathway
        itself (CLAUDE.md: that's data, not code) — it feeds the contact fact
        into the same pure ``rules_engine.evaluate`` every other alert goes
        through, so escalation only happens if a clinician actually
        configured a rule for repeated contact failure, at whatever
        severity/pathway they set."""
        now = datetime.datetime.fromisoformat(input.now_iso)
        patient_id = uuid.UUID(input.patient_id)
        with self._session_factory() as session:
            patient = session.get(Patient, patient_id)
            assert patient is not None
            facts = FactSnapshot(
                patient_id=patient_id,
                cohort_ids=frozenset(),
                as_of=now,
                contact=ContactFact(consecutive_failures=input.consecutive_failures),
            )
            results = evaluate_rules(session, facts=facts, now=now)
            triggered_by_call_id = (
                uuid.UUID(input.last_call_attempt_id) if input.last_call_attempt_id else None
            )
            for engine_alert, rule_version in results:
                alert_read = alerts_service.record_alert(
                    session,
                    engine_alert=engine_alert,
                    rule_version=rule_version,
                    triggered_by_call_id=triggered_by_call_id,
                )
                alert_row = session.get(Alert, alert_read.id)
                assert alert_row is not None
                dispatch_alert(
                    session,
                    alert=alert_row,
                    pathway=rule_version.engine_version.pathway,
                    rule_id=rule_version.rule_key,
                    severity=AlertSeverity(engine_alert.severity.value),
                    sla_minutes=rule_version.engine_version.sla_minutes,
                    patient_name=patient.full_name,
                    now=now,
                    channels=self._channels,
                )
            session.commit()
            return len(results)

    @activity.defn
    def run_escalation_sweep(self, now_iso: str) -> int:
        """3.3: notifier's SLA re-escalation, called from a Temporal timer
        (``EscalationSweepWorkflow``) instead of being left a bare callable."""
        now = datetime.datetime.fromisoformat(now_iso)
        with self._session_factory() as session:
            outcomes = notifier_run_escalation_sweep(session, now=now, channels=self._channels)
            session.commit()
            return len(outcomes)

    @activity.defn
    def materialise_care_progress(self, input: MaterialiseCareProgressInput) -> int:
        """PR-01: the nightly Care Progress score, called from
        ``CareProgressNightlyWorkflow`` for the previous calendar day
        (Asia/Kolkata) — see that workflow's docstring for why "yesterday"."""
        day = datetime.date.fromisoformat(input.day_iso)
        now = datetime.datetime.fromisoformat(input.now_iso)
        with self._session_factory() as session:
            written = materialise_care_progress_for_all_active(session, day, now=now)
            session.commit()
            return written

    @activity.defn
    def dispatch_daily_caregiver_summaries(self, input: MaterialiseCareProgressInput) -> int:
        """PR-01: the caregiver daily summary, sent right after
        ``materialise_care_progress`` in the same nightly tick — both are
        "yesterday, now that it's fully landed" batch jobs."""
        day = datetime.date.fromisoformat(input.day_iso)
        now = datetime.datetime.fromisoformat(input.now_iso)
        with self._session_factory() as session:
            sent = notifier_dispatch_daily_summaries(session, day, now=now, channels=self._channels)
            session.commit()
            return sent

    @activity.defn
    def complete_expired_programmes(self, today_iso: str) -> int:
        """4.3: the end-date half of programme completion. Every ``active``
        programme whose ``ends_on`` has passed is completed here, once a day,
        alongside the other nightly batch jobs — the care-team-instruction
        half is ``care_api.api.routers.activation``'s ``/complete`` endpoint,
        which calls the same ``lifecycle.complete_programme``."""
        today = datetime.date.fromisoformat(today_iso)
        with self._session_factory() as session:
            expired_ids = (
                session.execute(
                    select(CareProgramme.id).where(
                        CareProgramme.status == ProgrammeStatus.ACTIVE,
                        CareProgramme.ends_on <= today,
                    )
                )
                .scalars()
                .all()
            )
            for programme_id in expired_ids:
                # Re-checked by complete_programme itself too, but a between-
                # iterations race (e.g. a care-team instruction landing mid-
                # sweep) is a real, expected skip, not an error worth failing
                # the whole sweep over.
                try:
                    complete_programme(session, programme_id, actor_user_id=None)
                except ProgrammeNotActiveError:  # pragma: no cover - defensive race guard
                    continue
            session.commit()
            return len(expired_ids)


def _audit_call_attempt(session: Session, call: CallAttempt, *, event_type: str) -> None:
    record_audit_event(
        session,
        actor_kind="system",
        actor_id=None,
        patient_id=call.patient_id,
        event_type=event_type,
        subject_table="call_attempts",
        subject_id=call.id,
        after=CallAttemptRead.model_validate(call).model_dump(mode="json"),
    )
