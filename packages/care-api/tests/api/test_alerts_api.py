"""Phase 4 §2: the alerts API surface — acknowledge / close / action.

No endpoint creates an ``alerts`` row (that stays internal to the scheduler
and voice-runner's hot path via ``services.alerts.record_alert``), so these
tests seed one directly: a rule version through the real ``POST
/rules/versions`` endpoint (exercising the same wiring the dashboard rule
builder uses), then an ``alerts`` row via raw SQL against the owner
connection — the same pattern ``tests/conftest.py``'s ``seed_patient`` uses,
since the owner role is the table owner and isn't RLS-scoped.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text


def _create_rule_version(client: TestClient, actor_headers: dict[str, str]) -> str:
    response = client.post(
        "/rules/versions",
        json={
            "rule_key": "breathlessness-worsening",
            "scope_kind": "global",
            "conditions": {
                "join": "all_of",
                "rows": [{"fact": "symptoms.breathlessness.severity", "op": "gte", "value": 8}],
            },
            "severity": "critical",
            "sla_minutes": 30,
            "pathway": ["caregiver", "treating_doctor"],
            "hot": False,
        },
        headers=actor_headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _seed_alert(migrated_db: str, *, patient_id: str, rule_version_id: str) -> str:
    engine = create_engine(migrated_db)
    with engine.begin() as conn:
        alert_id = conn.execute(
            text(
                "INSERT INTO alerts (patient_id, rule_version_id, severity, fact_snapshot, "
                "sla_due_at) VALUES (:p, :rv, 'critical', '{}'::jsonb, now() + interval '30 "
                "minutes') RETURNING id"
            ),
            {"p": patient_id, "rv": rule_version_id},
        ).scalar_one()
    engine.dispose()
    return str(alert_id)


@pytest.fixture
def seeded_alert(
    client: TestClient,
    migrated_db: str,
    registered_patient: dict[str, Any],
    actor_headers: dict[str, str],
) -> str:
    rule_version_id = _create_rule_version(client, actor_headers)
    patient_id = registered_patient["patient"]["id"]
    return _seed_alert(migrated_db, patient_id=patient_id, rule_version_id=rule_version_id)


def test_acknowledge_alert_moves_state_to_acknowledged(
    client: TestClient, seeded_alert: str, actor_headers: dict[str, str]
) -> None:
    response = client.post(f"/alerts/{seeded_alert}/acknowledge", headers=actor_headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "acknowledged"


def test_acknowledge_alert_twice_is_conflict(
    client: TestClient, seeded_alert: str, actor_headers: dict[str, str]
) -> None:
    client.post(f"/alerts/{seeded_alert}/acknowledge", headers=actor_headers)

    response = client.post(f"/alerts/{seeded_alert}/acknowledge", headers=actor_headers)
    assert response.status_code == 409


def test_close_alert_moves_state_to_closed_and_records_closer(
    client: TestClient,
    seeded_alert: str,
    actor_headers: dict[str, str],
    seeded_user: dict[str, str],
) -> None:
    response = client.post(
        f"/alerts/{seeded_alert}/close", json={"note": "resolved by phone"}, headers=actor_headers
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "closed"
    assert body["closed_by_user_id"] == seeded_user["user_id"]


def test_close_alert_with_empty_body_is_allowed(
    client: TestClient, seeded_alert: str, actor_headers: dict[str, str]
) -> None:
    response = client.post(f"/alerts/{seeded_alert}/close", json={}, headers=actor_headers)
    assert response.status_code == 200, response.text


def test_action_alert_moves_state_to_actioned(
    client: TestClient, seeded_alert: str, actor_headers: dict[str, str]
) -> None:
    response = client.post(
        f"/alerts/{seeded_alert}/actions",
        json={"action": "called_caregiver", "note": None},
        headers=actor_headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["state"] == "actioned"


def test_action_alert_other_without_note_is_rejected(
    client: TestClient, seeded_alert: str, actor_headers: dict[str, str]
) -> None:
    response = client.post(
        f"/alerts/{seeded_alert}/actions",
        json={"action": "other", "note": None},
        headers=actor_headers,
    )
    assert response.status_code == 400


def test_action_alert_on_closed_alert_is_conflict(
    client: TestClient, seeded_alert: str, actor_headers: dict[str, str]
) -> None:
    client.post(f"/alerts/{seeded_alert}/close", json={}, headers=actor_headers)

    response = client.post(
        f"/alerts/{seeded_alert}/actions",
        json={"action": "no_action_needed", "note": None},
        headers=actor_headers,
    )
    assert response.status_code == 409


def test_action_records_alert_event_visible_via_re_actioning(
    client: TestClient, seeded_alert: str, actor_headers: dict[str, str]
) -> None:
    first = client.post(
        f"/alerts/{seeded_alert}/actions",
        json={"action": "called_caregiver", "note": None},
        headers=actor_headers,
    )
    assert first.status_code == 200, first.text

    # Re-actioning (e.g. "called caregiver" then later "escalated to doctor")
    # is a normal sequence, not an error.
    second = client.post(
        f"/alerts/{seeded_alert}/actions",
        json={"action": "escalated_to_doctor", "note": "on-call doctor phoned"},
        headers=actor_headers,
    )
    assert second.status_code == 200, second.text
    assert second.json()["state"] == "actioned"


def test_alert_in_another_facility_is_404_via_rls(
    client: TestClient, seeded_alert: str, migrated_db: str
) -> None:
    """RLS (DB-05), not a bespoke check: an actor from a facility other than
    the alert's own patient can't see the alert at all — mirrors
    ``test_patients_api.py``'s cross-facility 404 test for the same reason."""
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

    response = client.post(
        f"/alerts/{seeded_alert}/acknowledge",
        headers={"X-Acting-User-Id": str(other_user_id)},
    )
    assert response.status_code == 404
