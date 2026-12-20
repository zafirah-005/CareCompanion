"""Workflow orchestration tests against Temporal's time-skipping test
environment: real ``ProgrammeWorkflow``/``CallAttemptWorkflow`` code, but
activities are replaced by an in-memory fake that records what was asked of
it — the gate/retry decisions themselves are already covered as pure
functions (test_gating.py, test_retry.py); these tests are about whether the
workflow actually sequences them correctly, including the signal-driven
deferral and its safety-critical exception.

Plain ``asyncio.run`` wrapping, not ``pytest-asyncio`` — same convention
``voice-runner``'s own async tests already use in this repo.
"""

from __future__ import annotations

import asyncio
import datetime
import uuid
from collections.abc import Awaitable, Callable, Sequence
from concurrent.futures import ThreadPoolExecutor

from temporalio import activity
from temporalio.client import WorkflowHandle
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from scheduler.activities import (
    CallResult,
    EscalateContactFailureInput,
    PlaceCallInput,
    ProgrammeContext,
    RecordSkippedInput,
    SafetyCriticalDeferralInput,
)
from scheduler.workflows import (
    CallAttemptWorkflow,
    ProgrammeInput,
    ProgrammeWorkflow,
)

_PATIENT_ID = "11111111-1111-1111-1111-111111111111"
_PROGRAMME_ID = "22222222-2222-2222-2222-222222222222"

# A wide-open window with a single check-in at midnight so it always fires
# immediately, regardless of when the test happens to run — no dependence on
# wall-clock time of day.
_CONFIG = {
    "timezone": "UTC",
    "call_window": {"start": "00:00", "end": "23:59"},
    "check_in_times": ["00:00"],
    "dnd_windows": [],
}


class FakeActivities:
    """Records every activity call; ``load_programme_context`` reports the
    programme ACTIVE for exactly one day so the workflow's ``continue_as_new``
    loop terminates naturally instead of running forever."""

    def __init__(
        self,
        *,
        place_call_disposition: str = "completed",
        safety_critical: bool = False,
        consented: bool = True,
        max_attempts: int = 2,
        active_for_calls: int = 2,
        # "paused" — not "completed"/"withdrawn" — is the generic "make the
        # continue_as_new loop stop" stand-in most tests here rely on. Tests
        # that care specifically about the 4.3 closing-call behaviour pass
        # "completed" (or "withdrawn") explicitly.
        inactive_status: str = "paused",
        config_overrides: dict[str, object] | None = None,
    ) -> None:
        self.calls: list[tuple[str, object]] = []
        self.place_call_purposes: list[str] = []
        self._disposition = place_call_disposition
        self.safety_critical = safety_critical
        self.consented = consented
        self._active_for_calls = active_for_calls
        self._inactive_status = inactive_status
        self._config: dict[str, object] = {
            **_CONFIG,
            "retry": {"max_attempts": max_attempts, "retry_delay_minutes": 30},
            **(config_overrides or {}),
        }
        self.context_calls = 0

    @activity.defn
    def load_programme_context(self, programme_id: str) -> ProgrammeContext:
        self.calls.append(("load_programme_context", programme_id))
        self.context_calls += 1
        status = "active" if self.context_calls <= self._active_for_calls else self._inactive_status
        return ProgrammeContext(
            programme_status=status,
            call_config=self._config,
            patient_id=_PATIENT_ID,
            phone_e164="+919812345678",
            preferred_language="mr",
            voice_contact_consented=self.consented,
            data_processing_consented=self.consented,
        )

    @activity.defn
    def check_safety_critical(self, patient_id: str) -> bool:
        self.calls.append(("check_safety_critical", patient_id))
        return self.safety_critical

    @activity.defn
    def place_call(self, input: PlaceCallInput) -> CallResult:
        self.calls.append(("place_call", input.attempt_number))
        self.place_call_purposes.append(input.purpose)
        return CallResult(call_attempt_id=str(uuid.uuid4()), disposition=self._disposition)

    @activity.defn
    def record_skipped_attempt(self, input: RecordSkippedInput) -> CallResult:
        self.calls.append(("record_skipped_attempt", input.disposition))
        return CallResult(call_attempt_id=str(uuid.uuid4()), disposition=input.disposition)

    @activity.defn
    def note_safety_critical_deferral(self, input: SafetyCriticalDeferralInput) -> int:
        self.calls.append(("note_safety_critical_deferral", input.patient_id))
        return 1

    @activity.defn
    def compute_consecutive_failures(self, patient_id: str) -> int:
        self.calls.append(("compute_consecutive_failures", patient_id))
        return 2

    @activity.defn
    def escalate_contact_failure(self, input: EscalateContactFailureInput) -> int:
        self.calls.append(("escalate_contact_failure", input.consecutive_failures))
        return 1

    @activity.defn
    def run_escalation_sweep(self, now_iso: str) -> int:
        self.calls.append(("run_escalation_sweep", now_iso))
        return 0


def _action_counts(calls: Sequence[tuple[str, object]], name: str) -> int:
    return sum(1 for call_name, _ in calls if call_name == name)


async def _run_programme(
    fake: FakeActivities,
    task_queue: str,
    *,
    before_result: Callable[[WorkflowHandle], Awaitable[None]] | None = None,
    local_date_iso: str | None = None,
) -> FakeActivities:
    async with await WorkflowEnvironment.start_time_skipping() as env:
        with ThreadPoolExecutor(max_workers=8) as executor:
            async with Worker(
                env.client,
                task_queue=task_queue,
                workflows=[ProgrammeWorkflow, CallAttemptWorkflow],
                activities=[
                    fake.load_programme_context,
                    fake.check_safety_critical,
                    fake.place_call,
                    fake.record_skipped_attempt,
                    fake.note_safety_critical_deferral,
                    fake.compute_consecutive_failures,
                    fake.escalate_contact_failure,
                    fake.run_escalation_sweep,
                ],
                activity_executor=executor,
            ):
                handle = await env.client.start_workflow(
                    ProgrammeWorkflow.run,
                    ProgrammeInput(programme_id=_PROGRAMME_ID, local_date_iso=local_date_iso),
                    id=f"programme-{task_queue}",
                    task_queue=task_queue,
                    # execution_timeout is in *simulated* time under the
                    # time-skipping test environment: the workflow may sleep
                    # up to ~24h (to the next midnight boundary) before its
                    # first continue_as_new, however little real wall-clock
                    # time that takes to skip through.
                    execution_timeout=datetime.timedelta(days=3),
                )
                if before_result is not None:
                    await before_result(handle)
                await handle.result()
    return fake


def test_a_successfully_completed_call_needs_no_retry_or_escalation() -> None:
    fake = FakeActivities(place_call_disposition="completed")
    asyncio.run(_run_programme(fake, "happy-path"))

    assert _action_counts(fake.calls, "place_call") == 1
    assert _action_counts(fake.calls, "record_skipped_attempt") == 0
    assert _action_counts(fake.calls, "escalate_contact_failure") == 0


def test_deferral_is_honoured_when_not_safety_critical() -> None:
    fake = FakeActivities(safety_critical=False)

    async def _defer(handle: WorkflowHandle) -> None:
        # Long enough to outlast today's call window entirely, so the
        # ordinary (non-safety-critical) deferral runs out the clock rather
        # than eventually retrying within the same day.
        await handle.signal(ProgrammeWorkflow.request_no_call_now, 24 * 60)

    asyncio.run(_run_programme(fake, "deferral-ordinary", before_result=_defer))

    assert _action_counts(fake.calls, "place_call") == 0
    assert _action_counts(fake.calls, "record_skipped_attempt") == 1
    assert ("record_skipped_attempt", "skipped_deferred") in fake.calls
    assert _action_counts(fake.calls, "note_safety_critical_deferral") == 0


def test_safety_critical_contact_is_never_suppressed_by_a_deferral() -> None:
    """The one exception CLAUDE.md and the 3.3 brief both call out: this is
    the end-to-end version of test_gating.py's pure unit test."""
    fake = FakeActivities(safety_critical=True)

    async def _defer(handle: WorkflowHandle) -> None:
        await handle.signal(ProgrammeWorkflow.request_no_call_now, 60)

    asyncio.run(_run_programme(fake, "deferral-safety-critical", before_result=_defer))

    # The call to the patient is still not placed (the deferral request IS
    # honoured as far as "don't dial them right now" goes)...
    assert _action_counts(fake.calls, "place_call") == 0
    assert _action_counts(fake.calls, "record_skipped_attempt") == 1
    # ...but it's explicitly routed to the care team, not silently dropped.
    assert _action_counts(fake.calls, "note_safety_critical_deferral") == 1


def test_retries_exhaust_and_then_escalate() -> None:
    fake = FakeActivities(place_call_disposition="no_answer", max_attempts=2)
    asyncio.run(_run_programme(fake, "retry-escalate"))

    assert _action_counts(fake.calls, "place_call") == 2
    assert ("place_call", 1) in fake.calls
    assert ("place_call", 2) in fake.calls
    assert _action_counts(fake.calls, "compute_consecutive_failures") == 1
    assert _action_counts(fake.calls, "escalate_contact_failure") == 1


def test_a_non_active_programme_never_places_a_call() -> None:
    fake = FakeActivities()
    fake.context_calls = 10  # forces load_programme_context to report non-active immediately

    asyncio.run(_run_programme(fake, "paused-programme"))

    assert _action_counts(fake.calls, "load_programme_context") == 1
    assert _action_counts(fake.calls, "place_call") == 0


def test_programme_stops_mid_day_when_it_goes_inactive_before_the_reload() -> None:
    """ACTIVE for the initial load, but not by the time the mid-day reload
    (after the day's one check-in) runs — e.g. withdrawn consent flips the
    programme mid-day. The workflow must stop there rather than pressing on
    to a second check-in."""
    fake = FakeActivities(active_for_calls=1)

    asyncio.run(_run_programme(fake, "goes-inactive-mid-day"))

    assert _action_counts(fake.calls, "load_programme_context") == 2
    assert _action_counts(fake.calls, "place_call") == 1


def test_completed_programme_places_one_closing_call_then_stops() -> None:
    """4.3: once the reload between check-ins reports 'completed', the
    workflow places exactly one more call — purpose 'programme_closing' —
    before returning, on top of the ordinary check-in call already placed
    today."""
    fake = FakeActivities(active_for_calls=1, inactive_status="completed")

    asyncio.run(_run_programme(fake, "completed-programme"))

    assert _action_counts(fake.calls, "place_call") == 2
    assert fake.place_call_purposes[-1] == "programme_closing"


def test_completed_programme_places_a_closing_call_on_the_very_first_load_too() -> None:
    """4.3: the top-of-run non-active check (before the day's loop even
    starts) needs the same closing-call handling as the mid-day reload —
    e.g. the end date already passed by the time this execution's first
    ``load_programme_context`` call lands."""
    fake = FakeActivities(active_for_calls=0, inactive_status="completed")

    asyncio.run(_run_programme(fake, "completed-from-first-load"))

    assert _action_counts(fake.calls, "load_programme_context") == 1
    assert _action_counts(fake.calls, "place_call") == 1
    assert fake.place_call_purposes == ["programme_closing"]


def test_withdrawn_programme_places_no_closing_call() -> None:
    """4.3: withdrawal is confirmed by SMS (notifier), never by placing a
    voice call using the very consent that was just withdrawn."""
    fake = FakeActivities(active_for_calls=1, inactive_status="withdrawn")

    asyncio.run(_run_programme(fake, "withdrawn-programme"))

    assert _action_counts(fake.calls, "place_call") == 1  # the ordinary check-in only
    assert "programme_closing" not in fake.place_call_purposes


def test_a_future_check_in_time_is_slept_until_it_arrives() -> None:
    """Sets the day's check-in a few minutes ahead of "now" so the workflow
    actually takes the sleep-until-target branch, not the immediate-fire one
    every other test in this file relies on."""
    soon = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(minutes=5)).time()
    fake = FakeActivities(
        config_overrides={"check_in_times": [soon.strftime("%H:%M")]},
    )

    asyncio.run(_run_programme(fake, "future-check-in"))

    assert _action_counts(fake.calls, "place_call") == 1


def test_a_short_deferral_waits_then_retries_successfully() -> None:
    """A brief deferral clears well inside the call window: the gate returns
    WAIT (not STOP_FOR_TODAY), the workflow sleeps and tries again — and this
    time it goes through, unlike the all-day deferral test above."""
    fake = FakeActivities(place_call_disposition="completed")

    async def _defer_briefly(handle: WorkflowHandle) -> None:
        await handle.signal(ProgrammeWorkflow.request_no_call_now, 2)

    asyncio.run(_run_programme(fake, "short-deferral", before_result=_defer_briefly))

    assert _action_counts(fake.calls, "record_skipped_attempt") == 1
    assert ("record_skipped_attempt", "skipped_deferred") in fake.calls
    assert _action_counts(fake.calls, "place_call") == 1


def test_cancel_deferral_signal_clears_a_pending_deferral() -> None:
    fake = FakeActivities(place_call_disposition="completed")

    async def _defer_then_cancel(handle: WorkflowHandle) -> None:
        await handle.signal(ProgrammeWorkflow.request_no_call_now, 24 * 60)
        await handle.signal(ProgrammeWorkflow.cancel_deferral)

    asyncio.run(_run_programme(fake, "cancel-deferral", before_result=_defer_then_cancel))

    # The cancelled deferral never actually suppresses anything — no skipped
    # attempt is recorded, the call goes through on the first try.
    assert _action_counts(fake.calls, "record_skipped_attempt") == 0
    assert _action_counts(fake.calls, "place_call") == 1


def test_a_check_in_reached_after_its_own_window_already_closed_is_skipped_outright() -> None:
    """Pins the programme to a day far in the past (via ``local_date_iso``,
    not wall-clock racing) so ``target`` and ``window_end`` both land long
    before real "now" — the check-in is skipped without ever attempting the
    call or recording a disposition, deterministically exercising that
    branch rather than the immediate-fire path every other test relies on."""
    fake = FakeActivities()

    asyncio.run(_run_programme(fake, "window-already-closed", local_date_iso="2020-01-01"))

    assert _action_counts(fake.calls, "place_call") == 0
    assert _action_counts(fake.calls, "record_skipped_attempt") == 0
    # Every day it checks lands in the same already-closed situation, so it
    # keeps continuing-as-new until FakeActivities' active_for_calls cutoff
    # ends it — three initial loads, no mid-day reload in between (the
    # skip-continue jumps straight past that too).
    assert _action_counts(fake.calls, "load_programme_context") == 3


# EscalationSweepWorkflow itself (workflows.py) is deliberately not
# exercised end-to-end here: it runs forever by design (continue_as_new every
# tick, never returning), and racing that against handle.result()/an
# execution_timeout under the time-skipping test server proved to hang
# rather than resolve — apparently execution_timeout isn't honoured across a
# continue_as_new chain there. Its body is the exact same
# execute_activity -> sleep -> continue_as_new sequence ProgrammeWorkflow's
# tests above already exercise and prove correct; see the `pragma: no cover`
# on that workflow in workflows.py.
