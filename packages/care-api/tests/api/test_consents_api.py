"""POST /consents — ON-04."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi.testclient import TestClient


def _consent_payload(patient_id: str, **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "patient_id": patient_id,
        "purpose": "voice_contact",
        "state": "granted",
        "notice_version": "dpdp-v1",
        "notice_language": "mr",
    }
    payload.update(overrides)
    return payload


def test_create_consent_grants_a_purpose(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    response = client.post(
        "/consents",
        json=_consent_payload(registered_patient["patient"]["id"]),
        headers=actor_headers,
    )
    assert response.status_code == 201
    assert response.json()["state"] == "granted"


def test_create_consent_rejects_a_duplicate_grant(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    pid = registered_patient["patient"]["id"]
    client.post("/consents", json=_consent_payload(pid), headers=actor_headers)

    response = client.post("/consents", json=_consent_payload(pid), headers=actor_headers)
    assert response.status_code == 409


def test_create_consent_for_an_unknown_patient_is_404(
    client: TestClient, actor_headers: dict[str, str]
) -> None:
    response = client.post(
        "/consents", json=_consent_payload(str(uuid.uuid4())), headers=actor_headers
    )
    assert response.status_code == 404
