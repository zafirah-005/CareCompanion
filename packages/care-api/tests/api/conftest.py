"""Fixtures for the FastAPI layer: the real app, unmodified.

``DATABASE_URL`` (read by the real ``get_session`` dependency) already points at
the ``care_app`` role used everywhere else in this test session; ``migrated_db``
just needs to run first so the schema exists. No dependency overrides — this is
the same wiring that runs in production.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from care_api.api.app import create_app
from care_api.api.deps import reset_engine_cache_for_tests


@pytest.fixture
def client(migrated_db: str, app_url: str) -> Iterator[TestClient]:
    del migrated_db, app_url  # required only so this fixture skips cleanly without a DB
    # migrated_db just dropped and recreated care_app (see reset_engine_cache_for_tests'
    # docstring) — the app's cached engine must be rebuilt to re-authenticate.
    reset_engine_cache_for_tests()
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture
def seeded_user(migrated_db: str) -> dict[str, str]:
    """Insert one facility + active user (owner role, bypasses RLS — see
    ``seed_patient`` in tests/conftest.py for the same pattern). Returns their
    ids as strings so callers can use either the user id (for headers) or the
    facility id (to seed more data under the same facility).

    A real backing row is required now that most routers depend on
    ``get_actor_context`` (DB-05) — it resolves the header against a live
    ``users`` row, so a bare random UUID 404s immediately.
    """
    engine = create_engine(migrated_db)
    with engine.begin() as conn:
        facility_id = conn.execute(
            text("INSERT INTO facilities (name) VALUES ('Test Clinic') RETURNING id")
        ).scalar_one()
        user_id = conn.execute(
            text(
                "INSERT INTO users (facility_id, full_name, role) "
                "VALUES (:f, 'Dr. Test', 'clinician') RETURNING id"
            ),
            {"f": facility_id},
        ).scalar_one()
    engine.dispose()
    return {"user_id": str(user_id), "facility_id": str(facility_id)}


@pytest.fixture
def actor_headers(seeded_user: dict[str, str]) -> dict[str, str]:
    return {"X-Acting-User-Id": seeded_user["user_id"]}


@pytest.fixture
def facility_id(seeded_user: dict[str, str]) -> str:
    """The acting user's OWN facility, not an arbitrary new one.

    DB-05: ``POST /patients`` now rejects (403) a ``facility_id`` that doesn't
    match ``actor.facility_id`` — an actor may only onboard patients into
    their own facility (services.patients.register_patient). Every fixture
    built on this one (``registered_patient`` and everything downstream)
    needs to stay inside ``actor_headers``'s facility for that reason.
    """
    return seeded_user["facility_id"]


@pytest.fixture
def registered_patient(
    client: TestClient, facility_id: str, actor_headers: dict[str, str]
) -> dict[str, Any]:
    """A patient + draft programme, created through the real POST /patients."""
    response = client.post(
        "/patients",
        json={
            "facility_id": facility_id,
            "full_name": "Asha Patil",
            "phone_e164": "+919812345678",
            "preferred_language": "mr",
            "starts_on": "2026-09-01",
            "ends_on": "2026-10-01",
        },
        headers=actor_headers,
    )
    assert response.status_code == 201, response.text
    return response.json()
