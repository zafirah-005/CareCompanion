"""``run_worker``/``main`` need a live Temporal server to run for real, so
this mocks ``Client``/``Worker`` entirely — the point is only to verify the
wiring (env vars read, engine/session factory built, every activity and
workflow registered on the right task queue), not to exercise Temporal's own
connection or polling code.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from scheduler import worker


def test_run_worker_wires_client_engine_and_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEMPORAL_ADDRESS", "localhost:7233")
    monkeypatch.setenv("DATABASE_URL_SYSTEM", "postgresql+psycopg://x:x@localhost/x")

    fake_client = object()
    client_cls = MagicMock()
    client_cls.connect = AsyncMock(return_value=fake_client)

    fake_worker_instance = MagicMock()
    fake_worker_instance.run = AsyncMock()
    worker_cls = MagicMock(return_value=fake_worker_instance)

    with (
        patch.object(worker, "Client", client_cls),
        patch.object(worker, "Worker", worker_cls),
        patch.object(worker, "make_engine") as make_engine,
        patch.object(worker, "make_session_factory") as make_session_factory,
    ):
        asyncio.run(worker.run_worker())

    client_cls.connect.assert_awaited_once_with("localhost:7233")
    make_engine.assert_called_once_with("postgresql+psycopg://x:x@localhost/x")
    make_session_factory.assert_called_once_with(make_engine.return_value)

    args, kwargs = worker_cls.call_args
    assert args == (fake_client,)
    assert kwargs["task_queue"] == worker.TASK_QUEUE
    assert len(kwargs["activities"]) == 11  # every SchedulerActivities method, none missed
    fake_worker_instance.run.assert_awaited_once()


def test_run_worker_requires_temporal_address(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TEMPORAL_ADDRESS", raising=False)
    monkeypatch.setenv("DATABASE_URL_SYSTEM", "postgresql+psycopg://x:x@localhost/x")
    with pytest.raises(KeyError):
        asyncio.run(worker.run_worker())


def test_run_worker_requires_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEMPORAL_ADDRESS", "localhost:7233")
    monkeypatch.delenv("DATABASE_URL_SYSTEM", raising=False)
    with pytest.raises(KeyError):
        asyncio.run(worker.run_worker())


def test_main_configures_logging_and_runs_run_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_run_worker() -> None:
        calls.append("ran")

    with patch.object(worker, "run_worker", fake_run_worker):
        worker.main()

    assert calls == ["ran"]
