"""Worker process: registers every workflow/activity and polls one task
queue. Run it with ``python -m scheduler.worker`` (needs ``TEMPORAL_ADDRESS``
and ``DATABASE_URL_SYSTEM`` set — see ``.env.example``).

Activities run synchronous SQLAlchemy code, so they need a thread-pool
executor — Temporal's default assumes activities are ``async def``.

DB-05: this connects as ``care_system`` (``DATABASE_URL_SYSTEM``), not
``care_app`` (``DATABASE_URL``, care-api's own request path) — the scheduler
sweeps every active patient across every facility to evaluate rules
(``run_escalation_sweep``/``active_patient_ids``), with no single "acting
user" a facility-scoped RLS session could be built around. ``care_system`` has
the same grants as ``care_app`` but ``BYPASSRLS`` (migration 0005).
"""

from __future__ import annotations

import asyncio
import logging
import os
from concurrent.futures import ThreadPoolExecutor

from temporalio.client import Client
from temporalio.worker import Worker

from care_api.db import make_engine, make_session_factory
from scheduler.activities import SchedulerActivities
from scheduler.workflows import (
    CallAttemptWorkflow,
    CareProgressNightlyWorkflow,
    EscalationSweepWorkflow,
    ProgrammeWorkflow,
)

TASK_QUEUE = "care-companion-scheduler"

logger = logging.getLogger(__name__)


async def run_worker() -> None:
    temporal_address = os.environ["TEMPORAL_ADDRESS"]
    database_url = os.environ["DATABASE_URL_SYSTEM"]

    client = await Client.connect(temporal_address)
    engine = make_engine(database_url)
    session_factory = make_session_factory(engine)
    activities = SchedulerActivities(session_factory)

    with ThreadPoolExecutor(max_workers=20) as activity_executor:
        worker = Worker(
            client,
            task_queue=TASK_QUEUE,
            workflows=[
                ProgrammeWorkflow,
                CallAttemptWorkflow,
                EscalationSweepWorkflow,
                CareProgressNightlyWorkflow,
            ],
            activities=[
                activities.load_programme_context,
                activities.check_safety_critical,
                activities.place_call,
                activities.record_skipped_attempt,
                activities.note_safety_critical_deferral,
                activities.compute_consecutive_failures,
                activities.escalate_contact_failure,
                activities.run_escalation_sweep,
                activities.materialise_care_progress,
                activities.dispatch_daily_caregiver_summaries,
                activities.complete_expired_programmes,
            ],
            activity_executor=activity_executor,
        )
        logger.info("scheduler worker polling %s on %s", TASK_QUEUE, temporal_address)
        await worker.run()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_worker())


if __name__ == "__main__":  # pragma: no cover - exercised via the console script
    main()
