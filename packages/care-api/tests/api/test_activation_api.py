"""ON-06 over HTTP: activation-readiness (read-only) and activate."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient


def test_get_activation_readiness_lists_whats_missing(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    # Read-only in the RBAC sense (no state changes) — but DB-05's RLS still
    # needs a real actor to establish the session's facility context.
    response = client.get(
        f"/programmes/{registered_patient['programme']['id']}/activation-readiness",
        headers=actor_headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ready"] is False
    assert body["has_activated_components"] is False


def _complete_the_care_plan(
    client: TestClient, programme_id: str, patient_id: str, actor_headers: dict[str, str]
) -> None:
    medication_id = client.post(
        "/medications",
        json={"programme_id": programme_id, "name": "Aspirin"},
        headers=actor_headers,
    ).json()["id"]
    client.post(
        f"/medications/{medication_id}/schedules",
        json={
            "medication_id": medication_id,
            "quantity": "1 tablet",
            "times_of_day": ["08:00:00"],
            "effective_from": "2026-09-01",
        },
        headers=actor_headers,
    )
    for kind in ("meal", "hydration", "activity", "physiotherapy"):
        client.post(
            "/care-activities",
            json={"programme_id": programme_id, "kind": kind, "target": {}},
            headers=actor_headers,
        )
    client.post(
        "/vitals-config",
        json={
            "programme_id": programme_id,
            "vital": "spo2",
            "unit": "%",
            "plausible_min": 90,
            "plausible_max": 100,
        },
        headers=actor_headers,
    )
    client.post(
        "/appointments",
        json={
            "programme_id": programme_id,
            "kind": "follow_up",
            "scheduled_for": "2026-09-20T10:00:00Z",
        },
        headers=actor_headers,
    )
    client.put(
        f"/programmes/{programme_id}/activated-components",
        json={
            "components": [
                "medication",
                "meal",
                "hydration",
                "activity",
                "physiotherapy",
                "vitals",
                "appointments",
            ]
        },
        headers=actor_headers,
    )
    for purpose in ("voice_contact", "data_processing", "call_recording"):
        client.post(
            "/consents",
            json={
                "patient_id": patient_id,
                "purpose": purpose,
                "state": "granted",
                "notice_version": "dpdp-v1",
                "notice_language": "mr",
            },
            headers=actor_headers,
        )


def test_activate_succeeds_once_everything_is_complete(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    programme_id = registered_patient["programme"]["id"]
    patient_id = registered_patient["patient"]["id"]
    _complete_the_care_plan(client, programme_id, patient_id, actor_headers)

    readiness = client.get(
        f"/programmes/{programme_id}/activation-readiness", headers=actor_headers
    ).json()
    assert readiness["ready"] is True

    response = client.post(f"/programmes/{programme_id}/activate", headers=actor_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "active"
    assert body["activated_at"] is not None


def test_activate_an_already_active_programme_is_409(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    programme_id = registered_patient["programme"]["id"]
    patient_id = registered_patient["patient"]["id"]
    _complete_the_care_plan(client, programme_id, patient_id, actor_headers)
    client.post(f"/programmes/{programme_id}/activate", headers=actor_headers)

    response = client.post(f"/programmes/{programme_id}/activate", headers=actor_headers)
    assert response.status_code == 409


def test_complete_a_care_team_instructed_completion(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    """4.3: a care-team instruction to complete an active programme now."""
    programme_id = registered_patient["programme"]["id"]
    patient_id = registered_patient["patient"]["id"]
    _complete_the_care_plan(client, programme_id, patient_id, actor_headers)
    client.post(f"/programmes/{programme_id}/activate", headers=actor_headers)

    response = client.post(f"/programmes/{programme_id}/complete", headers=actor_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["completed_at"] is not None


def test_complete_a_draft_programme_is_409(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    programme_id = registered_patient["programme"]["id"]

    response = client.post(f"/programmes/{programme_id}/complete", headers=actor_headers)
    assert response.status_code == 409
