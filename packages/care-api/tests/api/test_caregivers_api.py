"""POST /caregivers — ON-03."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi.testclient import TestClient


def test_create_caregiver_returns_relationship_and_authorisation(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    response = client.post(
        "/caregivers",
        json={
            "patient_id": registered_patient["patient"]["id"],
            "full_name": "Sunil Patil",
            "relationship": "son",
            "phone_e164": "+919812345679",
            "authorised_categories": ["appointments"],
        },
        headers=actor_headers,
    )

    assert response.status_code == 201
    body = response.json()
    assert body["relationship"] == "son"
    assert body["authorised_categories"] == ["appointments"]


def test_create_caregiver_for_an_unknown_patient_is_404(
    client: TestClient, actor_headers: dict[str, str]
) -> None:
    response = client.post(
        "/caregivers",
        json={
            "patient_id": str(uuid.uuid4()),
            "full_name": "X",
            "relationship": "son",
            "phone_e164": "+919812345679",
        },
        headers=actor_headers,
    )
    assert response.status_code == 404
