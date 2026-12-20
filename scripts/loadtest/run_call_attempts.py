"""4.3 hardening: a 500-concurrent-call load test.

Real telephony can't be load-tested here — ``CarrierProvider``/Plivo/Exotel
are unimplemented (no carrier account exists yet, see docs/status.md). What
IS real and load-bearing: the scheduler's own concurrency path — a Temporal
worker executing many ``CallAttemptWorkflow`` runs at once, each writing a
real ``call_attempts`` row through a real Postgres connection — using the
exact same ``StubCallPlacer`` every test in this repo already uses. This
script exercises that path against a REAL (non-time-skipping) local Temporal
server and a real Postgres, and reports what actually bottlenecks first.

Going in, two known candidates worth watching:
  - ``scheduler.worker``'s ``ThreadPoolExecutor(max_workers=20)`` caps how
    many activities run at once, regardless of how many workflows are
    "running."
  - SQLAlchemy's default pool (``care_api.db.make_engine`` sets no
    ``pool_size``/``max_overflow``, so it's the library default: 5 + 10
    overflow = 15 connections) may exhaust well before 500 concurrent
    activities do.

Not part of `make check` / CI — this needs live Temporal + Postgres
(``make up``, then ``TEMPORAL_ADDRESS`` pointing at a running temporal
server) and takes real wall-clock time. Run from the repo root with the
workspace synced (``uv sync --all-packages``):

    uv run python scripts/loadtest/run_call_attempts.py --concurrency 500

Prints per-attempt latency percentiles, the error count, and total wall time.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from temporalio.client import Client
from temporalio.worker import Worker

from care_api.db import make_engine, make_session_factory
from care_api.db.models import CareProgramme, Facility, Patient
from scheduler.activities import SchedulerActivities
from scheduler.workflows import CallAttemptInput, CallAttemptWorkflow

_TASK_QUEUE = "care-companion-scheduler-loadtest"


@dataclass(frozen=True)
class _AttemptResult:
    latency_seconds: float
    error: str | None


def _seed_one_patient(database_url: str) -> tuple[str, str]:
    """One facility/patient/programme is enough — every concurrent attempt
    references the same real FK targets; the point is concurrency on the
    activity/DB path, not simulating distinct patients."""
    engine = make_engine(database_url)
    session_factory = make_session_factory(engine)
    with session_factory() as session:
        facility = Facility(name="Load Test Facility")
        session.add(facility)
        session.flush()
        patient = Patient(
            facility_id=facility.id,
            full_name="Load Test Patient",
            phone_e164="+910000000000",
            preferred_language="en",
        )
        session.add(patient)
        session.flush()
        programme = CareProgramme(
            patient_id=patient.id,
            starts_on=datetime.date(2026, 1, 1),
            ends_on=datetime.date(2026, 12, 31),
        )
        session.add(programme)
        session.flush()
        session.commit()
        patient_id, programme_id = str(patient.id), str(programme.id)
    engine.dispose()
    return patient_id, programme_id


async def _run_one_attempt(
    client: Client, *, patient_id: str, programme_id: str, i: int
) -> _AttemptResult:
    started = time.monotonic()
    try:
        await client.execute_workflow(
            CallAttemptWorkflow.run,
            CallAttemptInput(
                patient_id=patient_id,
                programme_id=programme_id,
                purpose="loadtest",
                phone_e164="+910000000000",
                language="en",
                attempt_number=1,
            ),
            id=f"loadtest-call-attempt-{i}-{uuid.uuid4()}",
            task_queue=_TASK_QUEUE,
        )
        return _AttemptResult(latency_seconds=time.monotonic() - started, error=None)
    except Exception as exc:  # a load test reports every failure, never masks one
        return _AttemptResult(latency_seconds=time.monotonic() - started, error=str(exc))


def _report(results: list[_AttemptResult], *, wall_seconds: float) -> None:
    latencies = sorted(r.latency_seconds for r in results)
    errors = [r for r in results if r.error is not None]

    def _pct(p: float) -> float:
        return latencies[min(int(len(latencies) * p), len(latencies) - 1)]

    print(f"attempts: {len(results)}  errors: {len(errors)}  wall time: {wall_seconds:.1f}s")
    print(
        f"latency (s) — min: {latencies[0]:.2f}  p50: {_pct(0.50):.2f}  "
        f"p95: {_pct(0.95):.2f}  p99: {_pct(0.99):.2f}  max: {latencies[-1]:.2f}"
    )
    if errors:
        print(f"first error: {errors[0].error}")


async def _main(*, concurrency: int, executor_workers: int) -> None:
    temporal_address = os.environ["TEMPORAL_ADDRESS"]
    database_url = os.environ["DATABASE_URL_SYSTEM"]

    patient_id, programme_id = _seed_one_patient(database_url)

    client = await Client.connect(temporal_address)
    engine = make_engine(database_url)
    session_factory = make_session_factory(engine)
    activities = SchedulerActivities(session_factory)

    with ThreadPoolExecutor(max_workers=executor_workers) as activity_executor:
        async with Worker(
            client,
            task_queue=_TASK_QUEUE,
            workflows=[CallAttemptWorkflow],
            activities=[activities.place_call],
            activity_executor=activity_executor,
        ):
            started = time.monotonic()
            results = await asyncio.gather(
                *(
                    _run_one_attempt(client, patient_id=patient_id, programme_id=programme_id, i=i)
                    for i in range(concurrency)
                )
            )
            wall_seconds = time.monotonic() - started

    engine.dispose()
    _report(list(results), wall_seconds=wall_seconds)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--concurrency", type=int, default=500)
    parser.add_argument(
        "--executor-workers",
        type=int,
        default=20,
        help="matches scheduler.worker's current ThreadPoolExecutor size by default, "
        "so this reproduces the same activity-concurrency ceiling production has today.",
    )
    args = parser.parse_args()
    asyncio.run(_main(concurrency=args.concurrency, executor_workers=args.executor_workers))


if __name__ == "__main__":
    main()
