"""GET /users?facility_id= — Phase 4 §3: feeds the dashboard's dev-only
"acting as" picker. Deliberately not behind get_actor_context (see
routers/users.py's docstring), so no actor_headers are needed here.
"""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text


def test_list_users_returns_only_the_requested_facilitys_active_users(
    client: TestClient, seeded_user: dict[str, str], migrated_db: str
) -> None:
    engine = create_engine(migrated_db)
    with engine.begin() as conn:
        other_facility_id = conn.execute(
            text("INSERT INTO facilities (name) VALUES ('Other Clinic') RETURNING id")
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO users (facility_id, full_name, role) "
                "VALUES (:f, 'Dr. Other', 'clinician')"
            ),
            {"f": other_facility_id},
        )
        conn.execute(
            text(
                "INSERT INTO users (facility_id, full_name, role, is_active) "
                "VALUES (:f, 'Retired Nurse', 'nurse', false)"
            ),
            {"f": seeded_user["facility_id"]},
        )
    engine.dispose()

    response = client.get("/users", params={"facility_id": seeded_user["facility_id"]})

    assert response.status_code == 200, response.text
    body = response.json()
    assert [u["id"] for u in body] == [seeded_user["user_id"]]
    assert body[0]["full_name"] == "Dr. Test"
    assert body[0]["role"] == "clinician"
