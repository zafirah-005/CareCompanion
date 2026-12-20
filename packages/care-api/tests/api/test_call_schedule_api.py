"""The schedule endpoints the dashboard's Schedule section uses."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text


def _url(patient: dict[str, Any], suffix: str = "") -> str:
    return f"/patients/{patient['patient']['id']}/call-schedule{suffix}"


def test_a_patient_starts_with_no_schedule(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    response = client.get(_url(registered_patient), headers=actor_headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["enabled"], body["daily_time"], body["next_call_at"]) == (False, None, None)
    assert body["max_attempts_per_day"] == 2 and body["attempts_today"] == 0


def test_setting_the_daily_call_shows_when_the_next_one_is(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    response = client.put(
        _url(registered_patient),
        json={"enabled": True, "daily_time": "09:00"},
        headers=actor_headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["enabled"] is True and body["daily_time"] == "09:00:00"
    assert body["next_call_at"] is not None
    assert client.get(_url(registered_patient), headers=actor_headers).json() == body


def test_turning_it_on_without_a_time_is_refused(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    response = client.put(_url(registered_patient), json={"enabled": True}, headers=actor_headers)

    assert response.status_code == 422
    assert "pick a time" in response.text


def test_call_in_one_minute_sets_a_one_shot(
    client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    response = client.post(_url(registered_patient, "/call-soon"), headers=actor_headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["once_at"] is not None and body["next_call_at"] == body["once_at"]
    assert body["enabled"] is False


def test_another_facilitys_patient_is_not_found(
    client: TestClient,
    registered_patient: dict[str, Any],
    actor_headers: dict[str, str],
    migrated_db: str,
) -> None:
    engine = create_engine(migrated_db)
    with engine.begin() as conn:
        facility = conn.execute(
            text("INSERT INTO facilities (name) VALUES ('Other Clinic') RETURNING id")
        ).scalar_one()
        other = conn.execute(
            text(
                "INSERT INTO patients (facility_id, full_name, phone_e164, preferred_language) "
                "VALUES (:f, 'Other Patient', '+919800000077', 'en') RETURNING id"
            ),
            {"f": facility},
        ).scalar_one()
    engine.dispose()
    del registered_patient

    for response in (
        client.get(f"/patients/{other}/call-schedule", headers=actor_headers),
        client.put(
            f"/patients/{other}/call-schedule", json={"enabled": False}, headers=actor_headers
        ),
        client.post(f"/patients/{other}/call-schedule/call-soon", headers=actor_headers),
    ):
        assert response.status_code == 404
