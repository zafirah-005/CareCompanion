"""The dev demo seed (care_api.dev_seed): an emptied database becomes demoable.

Real app, real database, real RLS. Regression for: ``GET /dashboard/patients``
returned 404 because the dashboard's default acting user did not exist.
"""

from __future__ import annotations

import datetime
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from care_api.api.app import create_app
from care_api.api.deps import reset_engine_cache_for_tests
from care_api.db import make_engine, make_session_factory
from care_api.dev_seed import DEMO_CLINICIAN_ID, DemoSeedResult, seed_demo_data
from care_api.services.calls import DialedCall, request_patient_call

PHONE = "+919812345678"
NOW = datetime.datetime(2026, 10, 13, 6, 0, tzinfo=datetime.UTC)

#: What the dashboard sends before anyone picks a user (dashboard/src/api/http.ts).
DASHBOARD_DEFAULT_ACTING_USER = "00000000-0000-0000-0000-000000000001"


class _FakeDialer:
    def __init__(self) -> None:
        self.started: list[tuple[uuid.UUID, uuid.UUID]] = []

    def start(self, *, patient_id: uuid.UUID, programme_id: uuid.UUID) -> DialedCall:
        self.started.append((patient_id, programme_id))
        return DialedCall(call_id=uuid.uuid4(), status="calling")


@pytest.fixture
def client(migrated_db: str, app_url: str) -> Iterator[TestClient]:
    del migrated_db, app_url
    reset_engine_cache_for_tests()
    with TestClient(create_app()) as test_client:
        yield test_client


def _seed(app_url: str) -> DemoSeedResult:
    engine = make_engine(app_url)
    session = make_session_factory(engine)()
    try:
        result = seed_demo_data(session, phone_e164=PHONE, now=NOW)
        session.commit()
        return result
    finally:
        session.close()
        engine.dispose()


def _count(migrated_db: str, table: str) -> int:
    engine = create_engine(migrated_db)
    with engine.connect() as conn:
        value = conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()
    engine.dispose()
    return int(value)


def test_dashboard_default_user_is_the_seeded_clinician() -> None:
    assert str(DEMO_CLINICIAN_ID) == DASHBOARD_DEFAULT_ACTING_USER


def test_emptied_database_404s_until_seeded(client: TestClient, app_url: str) -> None:
    headers = {"X-Acting-User-Id": DASHBOARD_DEFAULT_ACTING_USER}

    assert client.get("/facilities").status_code == 200
    assert client.get("/dashboard/patients", headers=headers).status_code == 404

    _seed(app_url)

    response = client.get("/dashboard/patients", headers=headers)
    assert response.status_code == 200, response.text
    rows = response.json()
    assert [row["full_name"] for row in rows] == ["Demo Patient"]


def test_seeded_patient_is_callable(app_url: str, migrated_db: str) -> None:
    result = _seed(app_url)
    dialer = _FakeDialer()

    engine = make_engine(app_url)
    session = make_session_factory(engine)()
    try:
        for key, value in (
            ("app.current_user_id", str(result.clinician_id)),
            ("app.current_facility_id", str(result.facility_id)),
            ("app.current_role", "clinician"),
        ):
            session.execute(text("SELECT set_config(:k, :v, true)"), {"k": key, "v": value})
        status = request_patient_call(
            session, result.patient_id, actor_user_id=result.clinician_id, dialer=dialer
        )
    finally:
        session.rollback()
        session.close()
        engine.dispose()

    assert status.status == "calling"
    assert dialer.started == [(result.patient_id, result.programme_id)]
    assert _count(migrated_db, "consents") == 3


def test_seed_is_idempotent_and_audited(app_url: str, migrated_db: str) -> None:
    first = _seed(app_url)
    audit_rows_after_first = _count(migrated_db, "audit_log")
    second = _seed(app_url)

    assert second == first
    for table, expected in (
        ("facilities", 1),
        ("users", 1),
        ("patients", 1),
        ("care_programmes", 1),
        ("consents", 3),
    ):
        assert _count(migrated_db, table) == expected, table
    assert _count(migrated_db, "audit_log") == audit_rows_after_first
    assert audit_rows_after_first > 0


def test_seeding_creates_the_draft_rules_once_for_the_demo_patient(
    app_url: str, migrated_db: str
) -> None:
    from care_api.dev_seed import DRAFT_RULES

    result = _seed(app_url)
    _seed(app_url)  # re-running must not add versions

    engine = create_engine(migrated_db)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT r.key, v.scope_kind, v.scope_ref, v.version FROM rule_versions v "
                "JOIN rules r ON r.id = v.rule_id ORDER BY r.key"
            )
        ).all()
    engine.dispose()
    assert [row[0] for row in rows] == sorted(rule.rule_key for rule in DRAFT_RULES)
    assert all(row[0].startswith("draft-") for row in rows)
    assert all(str(row[1]) == "patient" and row[2] == result.patient_id for row in rows)
    assert all(row[3] == 1 for row in rows)
