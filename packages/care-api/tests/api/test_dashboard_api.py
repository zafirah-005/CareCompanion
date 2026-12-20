"""Phase 4 §3: the dashboard's read surface — patient list, priority list,
consolidated patient view — end to end through the real ``client``.

Seeding follows ``tests/api/test_alerts_api.py``'s pattern: a rule version
through the real ``POST /rules/versions`` (exercising the same wiring the
rule builder uses), everything else via raw SQL against the owner
connection (bypasses RLS, same reasoning as ``tests/conftest.py``'s
``seed_patient``).

The cross-facility test is the most important one here, mirroring
``test_alerts_api.py``'s and ``test_patients_api.py``'s RLS tests: a second
facility's patient/alert must never appear in facility A's dashboard
responses.
"""

from __future__ import annotations

import datetime
import json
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


def _seed_dashboard_data(
    migrated_db: str, *, patient_id: str, programme_id: str, rule_version_id: str
) -> dict[str, str]:
    """Activates the (draft) programme and adds one of each: a worsening
    symptom report, a vital reading, an upcoming appointment, and an open
    critical alert whose fact_snapshot carries the worsening symptom
    verbatim (what the plain-words reason echoes)."""
    engine = create_engine(migrated_db)
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE care_programmes SET status = 'active' WHERE id = :p"),
            {"p": programme_id},
        )
        conn.execute(
            text(
                "INSERT INTO symptom_reports "
                "(patient_id, symptom, is_configured, capture, severity, trend, reported_on) "
                "VALUES (:pt, 'breathlessness', true, 'value', 9, 'worsened', CURRENT_DATE)"
            ),
            {"pt": patient_id},
        )
        conn.execute(
            text(
                "INSERT INTO vital_readings (patient_id, vital, capture, value, reported_at) "
                "VALUES (:pt, 'spo2', 'value', 94, now())"
            ),
            {"pt": patient_id},
        )
        conn.execute(
            text(
                "INSERT INTO appointments (programme_id, kind, scheduled_for, state) "
                "VALUES (:pg, 'follow_up', now() + interval '2 days', 'scheduled')"
            ),
            {"pg": programme_id},
        )
        alert_id = conn.execute(
            text(
                "INSERT INTO alerts "
                "(patient_id, rule_version_id, severity, state, fact_snapshot, sla_due_at) "
                "VALUES (:pt, :rv, 'critical', 'open', CAST(:fs AS jsonb), "
                "now() + interval '30 minutes') RETURNING id"
            ),
            {
                "pt": patient_id,
                "rv": rule_version_id,
                "fs": json.dumps(
                    {
                        "symptoms": {
                            "breathlessness": {
                                "capture": "value",
                                "severity": 9,
                                "trend": "worsened",
                                "worsening_day_count": 1,
                            }
                        }
                    }
                ),
            },
        ).scalar_one()
    engine.dispose()
    return {"alert_id": str(alert_id)}


@pytest.fixture
def dashboard_patient(
    client: TestClient,
    migrated_db: str,
    registered_patient: dict[str, Any],
    actor_headers: dict[str, str],
) -> dict[str, str]:
    rule_version_id = _create_rule_version(client, actor_headers)
    patient_id = registered_patient["patient"]["id"]
    programme_id = registered_patient["programme"]["id"]
    seeded = _seed_dashboard_data(
        migrated_db,
        patient_id=patient_id,
        programme_id=programme_id,
        rule_version_id=rule_version_id,
    )
    return {"patient_id": patient_id, "programme_id": programme_id, **seeded}


def _seed_other_facility_patient_with_alert(migrated_db: str) -> dict[str, str]:
    """A second facility, with its own active patient and open alert — the
    RLS isolation fixture every dashboard test below checks against."""
    engine = create_engine(migrated_db)
    with engine.begin() as conn:
        facility_id = conn.execute(
            text("INSERT INTO facilities (name) VALUES ('Other Clinic') RETURNING id")
        ).scalar_one()
        patient_id = conn.execute(
            text(
                "INSERT INTO patients (facility_id, full_name, phone_e164, preferred_language) "
                "VALUES (:f, 'Other Patient', '+919000099999', 'mr') RETURNING id"
            ),
            {"f": facility_id},
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO care_programmes (patient_id, starts_on, ends_on, status) "
                "VALUES (:p, '2026-09-01', '2026-10-01', 'active')"
            ),
            {"p": patient_id},
        )
        rule_id = conn.execute(
            text("INSERT INTO rules (key) VALUES ('other-facility-rule') RETURNING id")
        ).scalar_one()
        rule_version_id = conn.execute(
            text(
                "INSERT INTO rule_versions "
                "(rule_id, version, scope_kind, condition, severity, sla_minutes, pathway, hot, "
                "effective_from) "
                "VALUES (:r, 1, 'global', CAST(:c AS jsonb), 'high', 60, ARRAY['caregiver'], "
                "false, now()) RETURNING id"
            ),
            {
                "r": rule_id,
                "c": json.dumps({"kind": "comparison", "fact": "x", "op": "eq", "value": 1}),
            },
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO alerts (patient_id, rule_version_id, severity, state, fact_snapshot, "
                "sla_due_at) VALUES (:pt, :rv, 'high', 'open', '{}'::jsonb, "
                "now() + interval '60 minutes')"
            ),
            {"pt": patient_id, "rv": rule_version_id},
        )
    engine.dispose()
    return {"facility_id": str(facility_id), "patient_id": str(patient_id)}


# --------------------------------------------------------------------------- #
# GET /dashboard/patients
# --------------------------------------------------------------------------- #


def test_patient_summaries_includes_seeded_patient_with_correct_fields(
    client: TestClient, dashboard_patient: dict[str, str], actor_headers: dict[str, str]
) -> None:
    response = client.get("/dashboard/patients", headers=actor_headers)
    assert response.status_code == 200, response.text

    rows = response.json()
    row = next(r for r in rows if r["patient_id"] == dashboard_patient["patient_id"])
    assert row["full_name"] == "Asha Patil"
    assert row["open_alert_count"] == 1
    assert row["highest_open_alert_severity"] == "critical"
    assert row["symptom_trend_summary"] == "breathlessness: worsened"
    assert row["next_appointment_at"] is not None
    assert row["adherence_ratio"] is None  # no dose_events seeded, scheduled == 0


def test_patient_summaries_excludes_other_facilities_patients(
    client: TestClient,
    dashboard_patient: dict[str, str],
    actor_headers: dict[str, str],
    migrated_db: str,
) -> None:
    other = _seed_other_facility_patient_with_alert(migrated_db)

    response = client.get("/dashboard/patients", headers=actor_headers)
    assert response.status_code == 200, response.text

    ids = {r["patient_id"] for r in response.json()}
    assert dashboard_patient["patient_id"] in ids
    assert other["patient_id"] not in ids


# --------------------------------------------------------------------------- #
# GET /dashboard/priority
# --------------------------------------------------------------------------- #


def test_priority_list_ranks_seeded_patient_with_a_reason(
    client: TestClient, dashboard_patient: dict[str, str], actor_headers: dict[str, str]
) -> None:
    response = client.get("/dashboard/priority", headers=actor_headers)
    assert response.status_code == 200, response.text

    rows = response.json()
    row = next(r for r in rows if r["patient_id"] == dashboard_patient["patient_id"])
    assert row["highest_severity"] == "critical"
    assert row["open_alert_count"] == 1
    assert len(row["reasons"]) == 1
    assert "breathlessness-worsening" in row["reasons"][0]
    assert "breathlessness" in row["reasons"][0]
    # Ranks are 1-indexed and contiguous across the whole (facility-scoped) list.
    assert row["rank"] >= 1


def test_priority_list_excludes_other_facilities_alerts(
    client: TestClient,
    dashboard_patient: dict[str, str],
    actor_headers: dict[str, str],
    migrated_db: str,
) -> None:
    other = _seed_other_facility_patient_with_alert(migrated_db)

    response = client.get("/dashboard/priority", headers=actor_headers)
    assert response.status_code == 200, response.text

    ids = {r["patient_id"] for r in response.json()}
    assert dashboard_patient["patient_id"] in ids
    assert other["patient_id"] not in ids


# --------------------------------------------------------------------------- #
# GET /dashboard/patients/{patient_id}
# --------------------------------------------------------------------------- #


def test_patient_detail_returns_all_sections_populated(
    client: TestClient, dashboard_patient: dict[str, str], actor_headers: dict[str, str]
) -> None:
    response = client.get(
        f"/dashboard/patients/{dashboard_patient['patient_id']}", headers=actor_headers
    )
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["patient_id"] == dashboard_patient["patient_id"]
    assert body["full_name"] == "Asha Patil"
    assert len(body["symptom_timeline"]) == 1
    assert body["symptom_timeline"][0]["symptom"] == "breathlessness"
    assert len(body["vitals"]) == 1
    assert body["vitals"][0]["vital"] == "spo2"
    assert len(body["upcoming_appointments"]) == 1
    assert len(body["alerts"]) == 1
    assert body["alerts"][0]["rule_key"] == "breathlessness-worsening"
    assert body["alerts"][0]["events"] == []
    assert body["care_plan"] == {"medications": [], "care_activities": [], "vitals_config": []}
    assert body["call_history"] == []
    assert body["adherence"]["scheduled"] == 0
    assert body["adherence"]["adherence_ratio"] is None


def test_patient_detail_for_unknown_patient_is_404(
    client: TestClient, actor_headers: dict[str, str]
) -> None:
    response = client.get(
        "/dashboard/patients/00000000-0000-0000-0000-000000000000", headers=actor_headers
    )
    assert response.status_code == 404


def test_patient_detail_for_a_patient_in_another_facility_is_404_via_rls(
    client: TestClient, actor_headers: dict[str, str], migrated_db: str
) -> None:
    other = _seed_other_facility_patient_with_alert(migrated_db)

    response = client.get(f"/dashboard/patients/{other['patient_id']}", headers=actor_headers)
    assert response.status_code == 404


# --------------------------------------------------------------------------- #
# PR-01: GET /dashboard/patients/{patient_id}/progress, GET /dashboard/decline-review
# --------------------------------------------------------------------------- #


def _seed_progress_rows(
    migrated_db: str, *, patient_id: str, scores: list[tuple[str, float]]
) -> None:
    """``computed_at`` is set explicitly here — a fixed instant captured
    from Python's own clock, comfortably in the past — rather than left to
    ``care_progress_daily``'s ``server_default=now()``. The endpoint filters
    ``computed_at <= now`` using Python's own ``datetime.now(UTC)`` at
    request time; leaving this row's ``computed_at`` to the *database
    server's* clock made the test race two independent wall clocks across
    two separate connections, which only showed up as a flake under
    full-suite load (enough clock/scheduling skew for the just-inserted row
    to occasionally land *after* the request's `now`). Pinning a
    provably-past timestamp here removes the two-clock dependency entirely.
    """
    computed_at = datetime.datetime.now(datetime.UTC) - datetime.timedelta(minutes=1)
    engine = create_engine(migrated_db)
    with engine.begin() as conn:
        for on_date, score in scores:
            conn.execute(
                text(
                    "INSERT INTO care_progress_daily "
                    "(patient_id, on_date, score, components, weights_used, computed_at) "
                    "VALUES (:pt, :d, :s, '{}'::jsonb, '{}'::jsonb, :computed_at)"
                ),
                {"pt": patient_id, "d": on_date, "s": score, "computed_at": computed_at},
            )
    engine.dispose()


def test_patient_progress_returns_daily_rows_and_computed_trend(
    client: TestClient,
    dashboard_patient: dict[str, str],
    actor_headers: dict[str, str],
    migrated_db: str,
) -> None:
    _seed_progress_rows(
        migrated_db,
        patient_id=dashboard_patient["patient_id"],
        scores=[("2026-09-08", 60), ("2026-09-09", 65), ("2026-09-10", 90)],
    )

    response = client.get(
        f"/dashboard/patients/{dashboard_patient['patient_id']}/progress", headers=actor_headers
    )
    assert response.status_code == 200, response.text

    body = response.json()
    assert [row["on_date"] for row in body["daily"]] == ["2026-09-08", "2026-09-09", "2026-09-10"]
    assert body["latest_score"] == "90"
    assert body["trend_7d"] == "27.5"


def test_patient_progress_for_unknown_patient_is_404(
    client: TestClient, actor_headers: dict[str, str]
) -> None:
    response = client.get(
        "/dashboard/patients/00000000-0000-0000-0000-000000000000/progress",
        headers=actor_headers,
    )
    assert response.status_code == 404


def test_patient_progress_for_a_patient_in_another_facility_is_404_via_rls(
    client: TestClient, actor_headers: dict[str, str], migrated_db: str
) -> None:
    other = _seed_other_facility_patient_with_alert(migrated_db)

    response = client.get(
        f"/dashboard/patients/{other['patient_id']}/progress", headers=actor_headers
    )
    assert response.status_code == 404


def test_decline_review_orders_by_trend_most_declining_first(
    client: TestClient,
    dashboard_patient: dict[str, str],
    actor_headers: dict[str, str],
    migrated_db: str,
) -> None:
    _seed_progress_rows(
        migrated_db,
        patient_id=dashboard_patient["patient_id"],
        scores=[("2026-09-08", 90), ("2026-09-09", 85), ("2026-09-10", 60)],
    )

    response = client.get("/dashboard/decline-review", headers=actor_headers)
    assert response.status_code == 200, response.text

    body = response.json()
    assert len(body) == 1
    assert body[0]["patient_id"] == dashboard_patient["patient_id"]
    assert float(body[0]["trend_7d"]) < 0


def test_decline_review_excludes_other_facilities_patients(
    client: TestClient, actor_headers: dict[str, str], migrated_db: str
) -> None:
    _seed_other_facility_patient_with_alert(migrated_db)

    response = client.get("/dashboard/decline-review", headers=actor_headers)
    assert response.status_code == 200, response.text
    assert response.json() == []


# --------------------------------------------------------------------------- #
# GET /patients/{id}/alerts and the plain-words reason
# --------------------------------------------------------------------------- #


def test_patient_alerts_lists_each_alert_with_its_rule_and_a_plain_reason(
    client: TestClient, dashboard_patient: dict[str, str], actor_headers: dict[str, str]
) -> None:
    patient_id = dashboard_patient["patient_id"]
    response = client.get(f"/patients/{patient_id}/alerts", headers=actor_headers)

    assert response.status_code == 200, response.text
    [alert] = response.json()
    assert alert["rule_key"] == "breathlessness-worsening"
    assert alert["severity"] == "critical"
    assert alert["state"] == "open"
    assert alert["reason"].startswith("Breathlessness severity (out of 10) is 8 or more")
    assert "Draft rule" not in alert["reason"]  # signed-off key: no draft notice


def test_priority_list_reason_is_in_plain_words(
    client: TestClient, dashboard_patient: dict[str, str], actor_headers: dict[str, str]
) -> None:
    rows = client.get("/dashboard/priority", headers=actor_headers).json()
    row = next(r for r in rows if r["patient_id"] == dashboard_patient["patient_id"])

    assert row["reasons"][0].startswith(
        "breathlessness-worsening: Breathlessness severity (out of 10) is 8 or more"
    )


def test_patient_alerts_for_another_facilitys_patient_is_not_found(
    client: TestClient,
    dashboard_patient: dict[str, str],
    actor_headers: dict[str, str],
    migrated_db: str,
) -> None:
    del dashboard_patient
    other = _seed_other_facility_patient_with_alert(migrated_db)

    response = client.get(f"/patients/{other['patient_id']}/alerts", headers=actor_headers)

    assert response.status_code == 404
