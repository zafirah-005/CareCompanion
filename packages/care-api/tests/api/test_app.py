"""App wiring: health check and the ServiceError -> HTTP mapping."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi.testclient import TestClient


def test_healthz_ok(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_not_found_error_maps_to_404(
    client: TestClient, actor_headers: dict[str, str]
) -> None:
    # activation-readiness now requires get_actor_context (RLS, DB-05) — a
    # missing header is a 422 (FastAPI validation), not the 404 this test is
    # about, so a real actor is required to reach the NotFoundError path.
    response = client.get(
        f"/programmes/{uuid.uuid4()}/activation-readiness", headers=actor_headers
    )
    assert response.status_code == 404
    assert "not found" in response.json()["detail"]["message"]


def test_activation_blocked_error_returns_409_with_readiness_detail(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    programme_id = registered_patient["programme"]["id"]

    response = client.post(f"/programmes/{programme_id}/activate", headers=actor_headers)

    assert response.status_code == 409
    detail = response.json()["detail"]
    readiness = detail["readiness"]
    assert readiness["ready"] is False
    assert readiness["has_activated_components"] is False
    assert "voice_contact" in readiness["missing_consent_purposes"]
