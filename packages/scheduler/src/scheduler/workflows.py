"""Temporal workflows: one :class:`ProgrammeWorkflow` per patient programme,
one :class:`CallAttemptWorkflow` child execution per call attempt, and one
long-running :class:`EscalationSweepWorkflow` that replaces notifier's
``run_escalation_sweep`` bare callable with a durable Temporal timer.

Everything that decides *what happens next* — retry, wait, escalate, skip —
lives in the pure ``gating``/``retry`` modules; this file only sequences
activities and timers around those decisions, per CLAUDE.md's layer-3
boundary (decision logic is data/pure-function, not buried in orchestration
code with side effects).
"""

from __future__ import annotations

import datetime
import zoneinfo
from dataclasses import dataclass

from temporalio import workflow

# Everything below has real (non-deterministic-looking) dependencies —
# SQLAlchemy, care-api's DB layer — that only matter inside activities, never
# while the workflow itself runs. Passed through the sandbox unexecuted;
# workflow code only ever references these as types/names.
with workflow.unsafe.imports_passed_through():
    from care_api.db.enums import CallDisposition, ProgrammeStatus
    from scheduler.activities import (
        CallResult,
        EscalateContactFailureInput,
        MaterialiseCareProgressInput,
        PlaceCallInput,
        ProgrammeContext,
        RecordSkippedInput,
        SafetyCriticalDeferralInput,
        SchedulerActivities,
    )
    from scheduler.call_config import (
        CallWindowConfig,
        active_dnd_window,
        parse_call_config,
        window_end_for,
    )
    from scheduler.gating import GateAction, GateReason, check_gate
    from scheduler.retry import AttemptAction, decide_next_attempt

_ACTIVITY_TIMEOUT = datetime.timedelta(seconds=30)
_CALL_TIMEOUT = datetime.timedelta(minutes=5)

#: dialogue.py branches on this purpose to skip the check-in graph entirely
#: and speak only the programme-closing script (4.3).
_PROGRAMME_CLOSING_PURPOSE = "programme_closing"


@dataclass(frozen=True)
class CallAttemptInput:
    patient_id: str
    programme_id: str
    purpose: str
    phone_e164: str
    language: str
    attempt_number: int


@workflow.defn
class CallAttemptWorkflow:
    """One execution = one dial. Kept separate from ``ProgrammeWorkflow`` so
    each attempt has its own Temporal history/id and can be inspected,
    retried at the infra level, or replayed independently of the programme
    that spawned it."""

    @workflow.run
    async def run(self, input: CallAttemptInput) -> CallResult:
        # temporalio's execute_activity overloads are typed for plain
        # functions; a bound activity method (`self` as the first
        # positional) doesn't match any of them even though it's the
        # documented pattern for class-based activities (see worker.py).
        return await workflow.execute_activity(  # type: ignore[call-overload,no-any-return]
            SchedulerActivities.place_call,
            PlaceCallInput(
                patient_id=input.patient_id,
                programme_id=input.programme_id,
                purpose=input.purpose,
                attempt_number=input.attempt_number,
                phone_e164=input.phone_e164,
                language=input.language,
            ),
            start_to_close_timeout=_CALL_TIMEOUT,
        )


@dataclass(frozen=True)
class ProgrammeInput:
    programme_id: str
    purpose: str = "daily_checkin"
    #: Which local calendar date to run check-ins for. ``None`` means "today,
    #: in the programme's configured timezone" — set explicitly by
    #: ``continue_as_new`` for every day after the first.
    local_date_iso: str | None = None


@workflow.defn
class ProgrammeWorkflow:
    """One per patient programme. Runs one local calendar day of check-ins
    per execution, then ``continue_as_new``s into the next day — keeps
    history bounded for what is otherwise an indefinitely long-running
    workflow (the programme's duration)."""

    def __init__(self) -> None:
        self._deferred_until: datetime.datetime | None = None

    @workflow.signal
    def request_no_call_now(self, minutes: int) -> None:
        """A "don't call now" request. Honoured within the permitted call
        window (``gating.check_gate``) UNLESS the contact is safety-critical —
        that override is enforced in the gate, not here."""
        self._deferred_until = workflow.now() + datetime.timedelta(minutes=minutes)

    @workflow.signal
    def cancel_deferral(self) -> None:
        self._deferred_until = None

    @workflow.run
    async def run(self, input: ProgrammeInput) -> None:
        context: ProgrammeContext = await workflow.execute_activity(
            SchedulerActivities.load_programme_context,  # type: ignore[arg-type]
            input.programme_id,
            start_to_close_timeout=_ACTIVITY_TIMEOUT,
        )
        if context.programme_status != ProgrammeStatus.ACTIVE.value:
            # PL-02 pause/resume is a docs/phases.md cut-line item — out of
            # scope here. A non-active programme (paused, withdrawn,
            # completed, still draft) simply stops scheduling.
            if context.programme_status == ProgrammeStatus.COMPLETED.value:
                await self._deliver_closing_call(
                    programme_id=input.programme_id,
                    context=context,
                    date_token=workflow.now().date().isoformat(),
                )
            return

        config = parse_call_config(context.call_config)
        today = (
            datetime.date.fromisoformat(input.local_date_iso)
            if input.local_date_iso
            else workflow.now().astimezone(config.timezone).date()
        )
        window_end = window_end_for(config, today)

        for check_in_time in config.check_in_times:
            target = datetime.datetime.combine(today, check_in_time, tzinfo=config.timezone)
            now = workflow.now()
            if target > now:
                await workflow.sleep((target - now).total_seconds())
            elif target < now and now >= window_end:
                continue  # this check-in's own window already closed (e.g. after a long deferral)

            await self._run_check_in(
                programme_id=input.programme_id,
                purpose=input.purpose,
                context=context,
                config=config,
                today=today,
                window_end=window_end,
            )

            # Consent or activation status can change mid-day; reload before
            # the next check-in rather than trusting a stale snapshot.
            context = await workflow.execute_activity(
                SchedulerActivities.load_programme_context,  # type: ignore[arg-type]
                input.programme_id,
                start_to_close_timeout=_ACTIVITY_TIMEOUT,
            )
            if context.programme_status != ProgrammeStatus.ACTIVE.value:
                if context.programme_status == ProgrammeStatus.COMPLETED.value:
                    await self._deliver_closing_call(
                        programme_id=input.programme_id,
                        context=context,
                        date_token=today.isoformat(),
                    )
                return

        next_day = today + datetime.timedelta(days=1)
        midnight = datetime.datetime.combine(next_day, datetime.time.min, tzinfo=config.timezone)
        now = workflow.now()
        if midnight > now:
            await workflow.sleep((midnight - now).total_seconds())
        workflow.continue_as_new(
            ProgrammeInput(
                programme_id=input.programme_id,
                purpose=input.purpose,
                local_date_iso=next_day.isoformat(),
            )
        )

    async def _deliver_closing_call(
        self, *, programme_id: str, context: ProgrammeContext, date_token: str
    ) -> None:
        """4.3: the one call a completed programme still places — everything
        else about ``CallAttemptWorkflow``/``place_call`` (recording,
        disposition, audit) is identical to an ordinary check-in; only the
        purpose differs, which is what tells ``dialogue.py`` to skip straight
        to the closing script instead of running a check-in graph. Never
        called for a *withdrawn* programme — that confirmation goes by SMS
        (``notifier``), not a voice call using the very consent that was
        withdrawn."""
        await workflow.execute_child_workflow(
            CallAttemptWorkflow.run,
            CallAttemptInput(
                patient_id=context.patient_id,
                programme_id=programme_id,
                purpose=_PROGRAMME_CLOSING_PURPOSE,
                phone_e164=context.phone_e164,
                language=context.preferred_language,
                attempt_number=1,
            ),
            id=f"call-attempt-{programme_id}-{date_token}-{_PROGRAMME_CLOSING_PURPOSE}-1",
        )

    async def _run_check_in(
        self,
        *,
        programme_id: str,
        purpose: str,
        context: ProgrammeContext,
        config: CallWindowConfig,
        today: datetime.date,
        window_end: datetime.datetime,
    ) -> None:
        attempt_number = 1
        last_call_attempt_id: str | None = None

        while True:
            now = workflow.now()
            if now >= window_end:  # pragma: no cover - defensive: gating/retry
                # already guarantee no sleep is ever scheduled to land at or
                # past window_end; this only guards real-world timer jitter,
                # which a deterministic test can't reproduce.
                return

            local_time = now.astimezone(config.timezone).time()
            dnd = active_dnd_window(config, local_time)
            dnd_until = (
                datetime.datetime.combine(today, dnd.end, tzinfo=config.timezone) if dnd else None
            )

            is_safety_critical: bool = await workflow.execute_activity(
                SchedulerActivities.check_safety_critical,  # type: ignore[arg-type]
                context.patient_id,
                start_to_close_timeout=_ACTIVITY_TIMEOUT,
            )

            gate = check_gate(
                now=now,
                window_end=window_end,
                voice_contact_consented=context.voice_contact_consented,
                data_processing_consented=context.data_processing_consented,
                dnd_until=dnd_until,
                deferred_until=self._deferred_until,
                is_safety_critical=is_safety_critical,
            )

            if gate.action is not GateAction.PROCEED:
                assert gate.disposition is not None
                skipped: CallResult = await workflow.execute_activity(
                    SchedulerActivities.record_skipped_attempt,  # type: ignore[arg-type]
                    RecordSkippedInput(
                        patient_id=context.patient_id,
                        programme_id=programme_id,
                        purpose=purpose,
                        attempt_number=attempt_number,
                        disposition=gate.disposition.value,
                    ),
                    start_to_close_timeout=_ACTIVITY_TIMEOUT,
                )
                last_call_attempt_id = skipped.call_attempt_id

                if gate.reason is GateReason.SAFETY_CRITICAL_OVERRIDE:
                    await workflow.execute_activity(
                        SchedulerActivities.note_safety_critical_deferral,  # type: ignore[arg-type]
                        SafetyCriticalDeferralInput(
                            patient_id=context.patient_id,
                            now_iso=now.isoformat(),
                        ),
                        start_to_close_timeout=_ACTIVITY_TIMEOUT,
                    )
                    return

                if gate.action is GateAction.STOP_FOR_TODAY:
                    return

                assert gate.resume_at is not None
                await workflow.sleep((gate.resume_at - now).total_seconds())
                continue

            result = await workflow.execute_child_workflow(
                CallAttemptWorkflow.run,
                CallAttemptInput(
                    patient_id=context.patient_id,
                    programme_id=programme_id,
                    purpose=purpose,
                    phone_e164=context.phone_e164,
                    language=context.preferred_language,
                    attempt_number=attempt_number,
                ),
                id=f"call-attempt-{programme_id}-{today.isoformat()}-{purpose}-{attempt_number}",
            )
            last_call_attempt_id = result.call_attempt_id

            decision = decide_next_attempt(
                disposition=CallDisposition(result.disposition),
                attempt_number=attempt_number,
                now=workflow.now(),
                window_end=window_end,
                retry=config.retry,
            )

            if decision.action is AttemptAction.DONE:
                return

            if decision.action is AttemptAction.ESCALATE:
                consecutive: int = await workflow.execute_activity(
                    SchedulerActivities.compute_consecutive_failures,  # type: ignore[arg-type]
                    context.patient_id,
                    start_to_close_timeout=_ACTIVITY_TIMEOUT,
                )
                await workflow.execute_activity(
                    SchedulerActivities.escalate_contact_failure,  # type: ignore[arg-type]
                    EscalateContactFailureInput(
                        patient_id=context.patient_id,
                        programme_id=programme_id,
                        consecutive_failures=consecutive,
                        last_call_attempt_id=last_call_attempt_id,
                        now_iso=workflow.now().isoformat(),
                    ),
                    start_to_close_timeout=_ACTIVITY_TIMEOUT,
                )
                return

            assert decision.retry_at is not None
            attempt_number += 1
            await workflow.sleep((decision.retry_at - workflow.now()).total_seconds())


@dataclass(frozen=True)
class EscalationSweepInput:
    interval_seconds: int = 60


@workflow.defn
class EscalationSweepWorkflow:
    """3.3: notifier's SLA re-escalation, wired to a durable Temporal timer
    instead of a bare callable invoked from a cron job. One tick, then
    ``continue_as_new`` for the next — the standard Temporal "cron via
    continue_as_new" shape, so history never grows unbounded.

    Not exercised end-to-end in tests (pragma below): it runs forever by
    design, and racing that against a test-side timeout under the
    time-skipping test server hangs rather than resolving — see the note in
    test_workflows.py. Its body is the exact same
    execute_activity -> sleep -> continue_as_new sequence ProgrammeWorkflow's
    own (fully tested) run loop already proves correct.
    """

    @workflow.run
    async def run(self, input: EscalationSweepInput) -> None:  # pragma: no cover
        await workflow.execute_activity(
            SchedulerActivities.run_escalation_sweep,  # type: ignore[arg-type]
            workflow.now().isoformat(),
            start_to_close_timeout=datetime.timedelta(minutes=2),
        )
        await workflow.sleep(input.interval_seconds)
        workflow.continue_as_new(input)


@dataclass(frozen=True)
class CareProgressNightlyInput:
    #: Minutes after Asia/Kolkata midnight to run — gives the day's last
    #: check-in call attempts time to land before materialisation reads them.
    run_at_minutes_after_midnight: int = 15


@workflow.defn
class CareProgressNightlyWorkflow:
    """PR-01: the daily Care Progress score AND the caregiver daily summary
    (docs/prompts.md §4.2 groups both as "end of day" batch jobs), run once
    per calendar day (Asia/Kolkata) — the same tick -> sleep ->
    continue_as_new shape as ``EscalationSweepWorkflow`` (see that class's
    docstring for why this isn't a bare cron-invoked callable), but on a
    daily cadence and scoring/summarising "yesterday" rather than "now", so
    the full day's dose/check-in/activity data has already landed before
    either activity reads it. The summary runs second so it can report on
    the same day's materialised score if a future revision wants to.

    Not exercised end-to-end in tests, for the same reason
    ``EscalationSweepWorkflow`` isn't (see test_workflows.py): it runs
    forever by design. Both activities this calls —
    ``SchedulerActivities.materialise_care_progress`` and
    ``.dispatch_daily_caregiver_summaries`` — have their own DB-backed unit
    tests.
    """

    @workflow.run
    async def run(self, input: CareProgressNightlyInput) -> None:  # pragma: no cover
        now = workflow.now()
        ist_now = now.astimezone(zoneinfo.ZoneInfo("Asia/Kolkata"))
        yesterday = ist_now.date() - datetime.timedelta(days=1)

        activity_input = MaterialiseCareProgressInput(
            day_iso=yesterday.isoformat(), now_iso=now.isoformat()
        )
        await workflow.execute_activity(
            SchedulerActivities.materialise_care_progress,  # type: ignore[arg-type]
            activity_input,
            start_to_close_timeout=datetime.timedelta(minutes=10),
        )
        await workflow.execute_activity(
            SchedulerActivities.dispatch_daily_caregiver_summaries,  # type: ignore[arg-type]
            activity_input,
            start_to_close_timeout=datetime.timedelta(minutes=10),
        )
        # 4.3: the end-date half of programme completion — checked against
        # today (Asia/Kolkata), not yesterday like the two activities above,
        # since a programme whose ends_on is today has already run its last
        # scheduled check-in for the day.
        await workflow.execute_activity(
            SchedulerActivities.complete_expired_programmes,  # type: ignore[arg-type]
            ist_now.date().isoformat(),
            start_to_close_timeout=datetime.timedelta(minutes=10),
        )

        next_run_local = datetime.datetime.combine(
            ist_now.date(), datetime.time.min, tzinfo=ist_now.tzinfo
        ) + datetime.timedelta(days=1, minutes=input.run_at_minutes_after_midnight)
        if next_run_local <= ist_now:
            next_run_local += datetime.timedelta(days=1)
        await workflow.sleep((next_run_local - ist_now).total_seconds())
        workflow.continue_as_new(input)
