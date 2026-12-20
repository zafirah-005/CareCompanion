"""ON-02: medications, schedules, activities, vitals config, appointments,
and which components are activated.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi.testclient import TestClient


def test_create_medication_and_its_schedule(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    programme_id = registered_patient["programme"]["id"]

    med_response = client.post(
        "/medications",
        json={"programme_id": programme_id, "name": "Aspirin"},
        headers=actor_headers,
    )
    assert med_response.status_code == 201
    medication_id = med_response.json()["id"]

    sched_response = client.post(
        f"/medications/{medication_id}/schedules",
        json={
            "medication_id": medication_id,
            "quantity": "1 tablet",
            "times_of_day": ["08:00:00"],
            "effective_from": "2026-09-01",
        },
        headers=actor_headers,
    )
    assert sched_response.status_code == 201
    assert sched_response.json()["quantity"] == "1 tablet"


def test_create_medication_schedule_for_an_unknown_medication_is_404(
    client: TestClient, actor_headers: dict[str, str]
) -> None:
    response = client.post(
        f"/medications/{uuid.uuid4()}/schedules",
        json={
            "medication_id": str(uuid.uuid4()),
            "quantity": "1 tablet",
            "times_of_day": ["08:00:00"],
            "effective_from": "2026-09-01",
        },
        headers=actor_headers,
    )
    assert response.status_code == 404


def test_create_care_activity(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    response = client.post(
        "/care-activities",
        json={
            "programme_id": registered_patient["programme"]["id"],
            "kind": "hydration",
            "target": {"litres_per_day": 2},
        },
        headers=actor_headers,
    )
    assert response.status_code == 201
    assert response.json()["kind"] == "hydration"


def test_create_care_activity_with_an_unknown_kind_is_400(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    response = client.post(
        "/care-activities",
        json={
            "programme_id": registered_patient["programme"]["id"],
            "kind": "diet",
            "target": {},
        },
        headers=actor_headers,
    )
    assert response.status_code == 400


def test_create_vitals_config(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    response = client.post(
        "/vitals-config",
        json={
            "programme_id": registered_patient["programme"]["id"],
            "vital": "spo2",
            "unit": "%",
            "plausible_min": 90,
            "plausible_max": 100,
        },
        headers=actor_headers,
    )
    assert response.status_code == 201
    assert response.json()["vital"] == "spo2"


def test_create_appointment(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    response = client.post(
        "/appointments",
        json={
            "programme_id": registered_patient["programme"]["id"],
            "kind": "follow_up",
            "scheduled_for": "2026-09-20T10:00:00Z",
        },
        headers=actor_headers,
    )
    assert response.status_code == 201
    assert response.json()["kind"] == "follow_up"


def test_create_appointment_for_an_unknown_programme_is_404(
    client: TestClient, actor_headers: dict[str, str]
) -> None:
    response = client.post(
        "/appointments",
        json={
            "programme_id": str(uuid.uuid4()),
            "kind": "follow_up",
            "scheduled_for": "2026-09-20T10:00:00Z",
        },
        headers=actor_headers,
    )
    assert response.status_code == 404


def test_put_activated_components(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    programme_id = registered_patient["programme"]["id"]

    response = client.put(
        f"/programmes/{programme_id}/activated-components",
        json={"components": ["medication", "vitals"]},
        headers=actor_headers,
    )
    assert response.status_code == 200
    assert response.json()["activated_components"] == ["medication", "vitals"]


def test_put_activated_components_with_an_unknown_component_is_400(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    response = client.put(
        f"/programmes/{registered_patient['programme']['id']}/activated-components",
        json={"components": ["sleep_hygiene"]},
        headers=actor_headers,
    )
    assert response.status_code == 400
