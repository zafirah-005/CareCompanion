"""POST/GET /facilities."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_create_facility_returns_it(client: TestClient, actor_headers: dict[str, str]) -> None:
    response = client.post("/facilities", json={"name": "Sunrise Clinic"}, headers=actor_headers)

    assert response.status_code == 201
    assert response.json()["name"] == "Sunrise Clinic"


def test_create_facility_requires_the_acting_user_header(client: TestClient) -> None:
    response = client.post("/facilities", json={"name": "Sunrise Clinic"})
    assert response.status_code == 422


def test_list_facilities_includes_a_just_created_one(
    client: TestClient, actor_headers: dict[str, str]
) -> None:
    created = client.post("/facilities", json={"name": "Amber Clinic"}, headers=actor_headers)

    response = client.get("/facilities")

    assert response.status_code == 200
    ids = [f["id"] for f in response.json()]
    assert created.json()["id"] in ids


def test_list_facilities_needs_no_acting_user_header(client: TestClient) -> None:
    response = client.get("/facilities")
    assert response.status_code == 200
