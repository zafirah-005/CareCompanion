"""POST /patients — ON-01."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text


def _payload(facility_id: str, **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "facility_id": facility_id,
        "full_name": "Asha Patil",
        "phone_e164": "+919812345678",
        "preferred_language": "mr",
        "starts_on": "2026-09-01",
        "ends_on": "2026-10-01",
    }
    payload.update(overrides)
    return payload


def test_create_patient_returns_the_patient_and_its_draft_programme(
    client: TestClient, facility_id: str, actor_headers: dict[str, str]
) -> None:
    response = client.post("/patients", json=_payload(facility_id), headers=actor_headers)

    assert response.status_code == 201
    body = response.json()
    assert body["patient"]["full_name"] == "Asha Patil"
    assert body["programme"]["status"] == "draft"
    assert body["programme"]["patient_id"] == body["patient"]["id"]


def test_create_patient_rejects_a_malformed_phone_number(
    client: TestClient, facility_id: str, actor_headers: dict[str, str]
) -> None:
    response = client.post(
        "/patients", json=_payload(facility_id, phone_e164="12345"), headers=actor_headers
    )
    assert response.status_code == 422


def test_create_patient_for_an_unknown_facility_is_404(
    client: TestClient, actor_headers: dict[str, str]
) -> None:
    response = client.post("/patients", json=_payload(str(uuid.uuid4())), headers=actor_headers)
    assert response.status_code == 404


def test_create_patient_requires_the_acting_user_header(
    client: TestClient, facility_id: str
) -> None:
    response = client.post("/patients", json=_payload(facility_id))
    assert response.status_code == 422


# --------------------------------------------------------------------------- #
# PATCH /patients/{id}/preferred-language — CV-12
# --------------------------------------------------------------------------- #


def test_update_preferred_language_returns_the_updated_patient(
    client: TestClient, registered_patient: dict[str, object], actor_headers: dict[str, str]
) -> None:
    patient_id = registered_patient["patient"]["id"]

    response = client.patch(
        f"/patients/{patient_id}/preferred-language",
        json={"language": "hi"},
        headers=actor_headers,
    )

    assert response.status_code == 200
    assert response.json()["preferred_language"] == "hi"


def test_update_preferred_language_for_an_unknown_patient_is_404(
    client: TestClient, actor_headers: dict[str, str]
) -> None:
    response = client.patch(
        f"/patients/{uuid.uuid4()}/preferred-language",
        json={"language": "hi"},
        headers=actor_headers,
    )
    assert response.status_code == 404


def test_update_preferred_language_for_a_patient_in_another_facility_is_404_db05(
    client: TestClient, registered_patient: dict[str, object], migrated_db: str
) -> None:
    """RLS (DB-05), not a bespoke check: an actor from a facility other than
    the patient's own can't see the patient row at all, so this 404s exactly
    like an unknown patient — get_actor_context sets the *acting* user's own
    facility, and RLS does the rest."""
    engine = create_engine(migrated_db)
    with engine.begin() as conn:
        other_facility_id = conn.execute(
            text("INSERT INTO facilities (name) VALUES ('Other Clinic') RETURNING id")
        ).scalar_one()
        other_user_id = conn.execute(
            text(
                "INSERT INTO users (facility_id, full_name, role) "
                "VALUES (:f, 'Dr. Other', 'clinician') RETURNING id"
            ),
            {"f": other_facility_id},
        ).scalar_one()
    engine.dispose()

    patient_id = registered_patient["patient"]["id"]
    response = client.patch(
        f"/patients/{patient_id}/preferred-language",
        json={"language": "hi"},
        headers={"X-Acting-User-Id": str(other_user_id)},
    )
    assert response.status_code == 404


def test_update_preferred_language_rejects_an_unsupported_language_code(
    client: TestClient, registered_patient: dict[str, object], actor_headers: dict[str, str]
) -> None:
    patient_id = registered_patient["patient"]["id"]

    response = client.patch(
        f"/patients/{patient_id}/preferred-language",
        json={"language": "gu"},
        headers=actor_headers,
    )
    assert response.status_code == 422


def test_update_preferred_language_requires_the_acting_user_header(
    client: TestClient, registered_patient: dict[str, object]
) -> None:
    patient_id = registered_patient["patient"]["id"]

    response = client.patch(f"/patients/{patient_id}/preferred-language", json={"language": "hi"})
    assert response.status_code == 422
