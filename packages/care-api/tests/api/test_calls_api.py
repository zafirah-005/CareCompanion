"""Starting a call from the dashboard, and reading how it went.

voice-runner is replaced by a fake dialer (the one thing that cannot run in a
test); everything else is the real app, database and RLS.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from care_api.api.app import create_app
from care_api.api.deps import reset_engine_cache_for_tests
from care_api.api.routers.calls import get_call_dialer
from care_api.services.calls import CallRefusedError, DialedCall, HttpCallDialer


class _FakeDialer:
    def __init__(self, *, refuse: CallRefusedError | None = None) -> None:
        self.refuse = refuse
        self.started: list[tuple[uuid.UUID, uuid.UUID]] = []
        self.call_id = uuid.uuid4()

    def start(self, *, patient_id: uuid.UUID, programme_id: uuid.UUID) -> DialedCall:
        if self.refuse is not None:
            raise self.refuse
        self.started.append((patient_id, programme_id))
        return DialedCall(call_id=self.call_id, status="calling")


@pytest.fixture
def dialer() -> _FakeDialer:
    return _FakeDialer()


@pytest.fixture
def calls_client(migrated_db: str, app_url: str, dialer: _FakeDialer) -> Iterator[TestClient]:
    del migrated_db, app_url
    reset_engine_cache_for_tests()
    app = create_app()
    app.dependency_overrides[get_call_dialer] = lambda: dialer
    with TestClient(app) as test_client:
        yield test_client


def _owner(migrated_db: str, sql: str, **params: Any) -> None:
    engine = create_engine(migrated_db)
    with engine.begin() as conn:
        conn.execute(text(sql), params)
    engine.dispose()


def _make_callable(migrated_db: str, registered_patient: dict[str, Any]) -> None:
    """Active programme + voice-contact consent, straight in the database: the
    onboarding path to get here is covered by test_activation_api."""
    _owner(
        migrated_db,
        "UPDATE care_programmes SET status = 'active' WHERE id = :p",
        p=registered_patient["programme"]["id"],
    )
    _owner(
        migrated_db,
        "INSERT INTO consents (patient_id, purpose, state, granted_at, notice_version, "
        "notice_language) VALUES (:p, 'voice_contact', 'granted', now(), 'v1', 'mr')",
        p=registered_patient["patient"]["id"],
    )


def test_starting_a_call_asks_voice_runner_and_audits_the_request(
    calls_client: TestClient,
    migrated_db: str,
    registered_patient: dict[str, Any],
    actor_headers: dict[str, str],
    seeded_user: dict[str, str],
    dialer: _FakeDialer,
) -> None:
    _make_callable(migrated_db, registered_patient)
    patient_id = registered_patient["patient"]["id"]

    response = calls_client.post(f"/patients/{patient_id}/calls", headers=actor_headers)

    assert response.status_code == 201, response.text
    assert response.json() == {
        "call_id": str(dialer.call_id),
        "patient_id": patient_id,
        "status": "calling",
        "started_at": None,
        "ended_at": None,
        "answers": [],
    }
    assert dialer.started == [
        (uuid.UUID(patient_id), uuid.UUID(registered_patient["programme"]["id"]))
    ]
    engine = create_engine(migrated_db)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT actor_kind, actor_id, event_type, subject_id FROM audit_log "
                "WHERE event_type = 'call.requested'"
            )
        ).all()
    engine.dispose()
    assert [(r.actor_kind, str(r.actor_id), str(r.subject_id)) for r in rows] == [
        ("user", seeded_user["user_id"], str(dialer.call_id))
    ]


def test_a_patient_with_no_active_programme_is_not_called(
    calls_client: TestClient,
    registered_patient: dict[str, Any],
    actor_headers: dict[str, str],
    dialer: _FakeDialer,
) -> None:
    patient_id = registered_patient["patient"]["id"]  # still a draft programme

    response = calls_client.post(f"/patients/{patient_id}/calls", headers=actor_headers)

    assert response.status_code == 409
    assert "active programme" in response.json()["detail"]["message"]
    assert dialer.started == []


def test_a_patient_without_voice_contact_consent_is_not_called(
    calls_client: TestClient,
    migrated_db: str,
    registered_patient: dict[str, Any],
    actor_headers: dict[str, str],
    dialer: _FakeDialer,
) -> None:
    _make_callable(migrated_db, registered_patient)
    _owner(migrated_db, "UPDATE consents SET state = 'withdrawn', withdrawn_at = now()")
    patient_id = registered_patient["patient"]["id"]

    response = calls_client.post(f"/patients/{patient_id}/calls", headers=actor_headers)

    assert response.status_code == 409
    assert "consent" in response.json()["detail"]["message"]
    assert dialer.started == []


def test_an_unknown_patient_is_a_404(
    calls_client: TestClient, actor_headers: dict[str, str], dialer: _FakeDialer
) -> None:
    response = calls_client.post(f"/patients/{uuid.uuid4()}/calls", headers=actor_headers)

    assert response.status_code == 404
    assert dialer.started == []


def test_a_refusal_from_voice_runner_is_passed_back_with_its_reason(
    calls_client: TestClient,
    migrated_db: str,
    registered_patient: dict[str, Any],
    actor_headers: dict[str, str],
    dialer: _FakeDialer,
) -> None:
    _make_callable(migrated_db, registered_patient)
    dialer.refuse = CallRefusedError(403, "this patient's number is not allowlisted")
    patient_id = registered_patient["patient"]["id"]

    response = calls_client.post(f"/patients/{patient_id}/calls", headers=actor_headers)

    assert response.status_code == 403
    assert response.json()["detail"]["message"] == "this patient's number is not allowlisted"
    engine = create_engine(migrated_db)
    with engine.connect() as conn:  # nothing was started, so nothing is audited
        assert (
            conn.execute(
                text("SELECT count(*) FROM audit_log WHERE event_type = 'call.requested'")
            ).scalar_one()
            == 0
        )
    engine.dispose()


def _seed_call(migrated_db: str, registered_patient: dict[str, Any], **call: Any) -> str:
    call_id = str(uuid.uuid4())
    engine = create_engine(migrated_db)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO call_attempts (id, patient_id, programme_id, direction, purpose, "
                "started_at, ended_at, disposition, language_used, created_at) VALUES (:id, "
                ":patient, :programme, 'outbound', 'morning_checkin', now(), :ended_at, "
                ":disposition, CAST(:language AS language_code), "
                "COALESCE(CAST(:created_at AS timestamptz), now()))"
            ),
            {
                "id": call_id,
                "patient": registered_patient["patient"]["id"],
                "programme": registered_patient["programme"]["id"],
                "ended_at": call.get("ended_at"),
                "disposition": call.get("disposition"),
                "language": call.get("language"),
                "created_at": call.get("created_at"),
            },
        )
        for symptom, capture, severity in call.get("answers", ()):
            conn.execute(
                text(
                    "INSERT INTO symptom_reports (patient_id, symptom, is_configured, capture, "
                    "severity, reported_on, call_id) VALUES (:patient, :symptom, true, :capture, "
                    ":severity, current_date, :call)"
                ),
                {
                    "patient": registered_patient["patient"]["id"],
                    "symptom": symptom,
                    "capture": capture,
                    "severity": severity,
                    "call": call_id,
                },
            )
    engine.dispose()
    return call_id


def test_a_call_in_progress_reads_as_calling_with_the_answers_so_far(
    calls_client: TestClient,
    migrated_db: str,
    registered_patient: dict[str, Any],
    actor_headers: dict[str, str],
) -> None:
    call_id = _seed_call(migrated_db, registered_patient, answers=[("pain", "value", 7)])
    patient_id = registered_patient["patient"]["id"]

    response = calls_client.get(f"/patients/{patient_id}/calls/{call_id}", headers=actor_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "calling"
    assert body["ended_at"] is None
    assert body["answers"] == [{"symptom": "pain", "capture": "value", "severity": 7}]


@pytest.mark.parametrize(
    ("disposition", "expected"),
    [
        ("completed", "completed"),
        ("no_answer", "no_answer"),
        ("unreachable", "unreachable"),
        (None, "ended"),
    ],
)
def test_a_finished_call_reads_as_its_disposition(
    calls_client: TestClient,
    migrated_db: str,
    registered_patient: dict[str, Any],
    actor_headers: dict[str, str],
    disposition: str | None,
    expected: str,
) -> None:
    call_id = _seed_call(
        migrated_db,
        registered_patient,
        ended_at="2026-09-01T10:00:00+00:00",
        disposition=disposition,
    )
    patient_id = registered_patient["patient"]["id"]

    response = calls_client.get(f"/patients/{patient_id}/calls/{call_id}", headers=actor_headers)

    assert response.json()["status"] == expected


def test_an_answer_that_was_not_captured_is_shown_without_a_number(
    calls_client: TestClient,
    migrated_db: str,
    registered_patient: dict[str, Any],
    actor_headers: dict[str, str],
) -> None:
    call_id = _seed_call(
        migrated_db,
        registered_patient,
        ended_at="2026-09-01T10:00:00+00:00",
        disposition="partial",
        answers=[("pain", "not_captured", None)],
    )
    patient_id = registered_patient["patient"]["id"]

    body = calls_client.get(f"/patients/{patient_id}/calls/{call_id}", headers=actor_headers).json()

    assert body["answers"] == [{"symptom": "pain", "capture": "not_captured", "severity": None}]


def test_another_patients_call_id_is_a_404(
    calls_client: TestClient,
    migrated_db: str,
    registered_patient: dict[str, Any],
    actor_headers: dict[str, str],
) -> None:
    call_id = _seed_call(migrated_db, registered_patient)

    response = calls_client.get(f"/patients/{uuid.uuid4()}/calls/{call_id}", headers=actor_headers)

    assert response.status_code == 404


# --------------------------------------------------------------------------- #
# GET /patients/{id}/calls: "Recent calls", read back from the database
# --------------------------------------------------------------------------- #


def test_recent_calls_are_newest_first_with_status_language_and_saved_answers(
    calls_client: TestClient,
    migrated_db: str,
    registered_patient: dict[str, Any],
    actor_headers: dict[str, str],
) -> None:
    older = _seed_call(
        migrated_db,
        registered_patient,
        created_at="2026-09-01T10:00:00+00:00",
        ended_at="2026-09-01T10:05:00+00:00",
        disposition="completed",
        language="mr",
        answers=[("pain", "value", 5), ("breathlessness", "value", 10)],
    )
    newer = _seed_call(
        migrated_db,
        registered_patient,
        created_at="2026-09-02T10:00:00+00:00",
        ended_at="2026-09-02T10:01:00+00:00",
        disposition="partial",
        language="hi",
        answers=[("pain", "refused", None)],
    )
    patient_id = registered_patient["patient"]["id"]

    response = calls_client.get(f"/patients/{patient_id}/calls", headers=actor_headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert [call["call_id"] for call in body] == [newer, older]
    assert [(c["status"], c["language"]) for c in body] == [("partial", "hi"), ("completed", "mr")]
    assert body[0]["answers"] == [{"symptom": "pain", "capture": "refused", "severity": None}]
    assert body[1]["answers"] == [
        {"symptom": "pain", "capture": "value", "severity": 5},
        {"symptom": "breathlessness", "capture": "value", "severity": 10},
    ]
    assert body[1]["ended_at"] is not None


def test_recent_calls_show_a_call_in_progress_as_calling_with_answers_so_far(
    calls_client: TestClient,
    migrated_db: str,
    registered_patient: dict[str, Any],
    actor_headers: dict[str, str],
) -> None:
    _seed_call(migrated_db, registered_patient, answers=[("pain", "value", 3)])
    patient_id = registered_patient["patient"]["id"]

    body = calls_client.get(f"/patients/{patient_id}/calls", headers=actor_headers).json()

    assert [(c["status"], c["ended_at"], c["language"]) for c in body] == [("calling", None, None)]
    assert body[0]["answers"] == [{"symptom": "pain", "capture": "value", "severity": 3}]


def test_recent_calls_are_limited_to_the_latest_twenty(
    calls_client: TestClient,
    migrated_db: str,
    registered_patient: dict[str, Any],
    actor_headers: dict[str, str],
) -> None:
    engine = create_engine(migrated_db)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO call_attempts (patient_id, programme_id, direction, purpose, "
                "created_at) SELECT :patient, :programme, 'outbound', 'morning_checkin', "
                "now() - make_interval(mins => n) FROM generate_series(1, 25) AS n"
            ),
            {
                "patient": registered_patient["patient"]["id"],
                "programme": registered_patient["programme"]["id"],
            },
        )
    engine.dispose()
    patient_id = registered_patient["patient"]["id"]

    body = calls_client.get(f"/patients/{patient_id}/calls", headers=actor_headers).json()

    assert len(body) == 20
    assert [c["placed_at"] for c in body] == sorted((c["placed_at"] for c in body), reverse=True)


def test_a_patient_with_no_calls_has_an_empty_list(
    calls_client: TestClient, registered_patient: dict[str, Any], actor_headers: dict[str, str]
) -> None:
    patient_id = registered_patient["patient"]["id"]

    response = calls_client.get(f"/patients/{patient_id}/calls", headers=actor_headers)

    assert response.status_code == 200
    assert response.json() == []


def test_recent_calls_of_an_unknown_patient_are_a_404(
    calls_client: TestClient, actor_headers: dict[str, str]
) -> None:
    response = calls_client.get(f"/patients/{uuid.uuid4()}/calls", headers=actor_headers)

    assert response.status_code == 404


def test_recent_calls_of_a_patient_in_another_facility_are_a_404(
    calls_client: TestClient, migrated_db: str, actor_headers: dict[str, str]
) -> None:
    engine = create_engine(migrated_db)
    with engine.begin() as conn:
        facility = conn.execute(
            text("INSERT INTO facilities (name) VALUES ('Other Clinic') RETURNING id")
        ).scalar_one()
        other_patient = conn.execute(
            text(
                "INSERT INTO patients (facility_id, full_name, phone_e164, preferred_language) "
                "VALUES (:f, 'Other Patient', '+919000000001', 'mr') RETURNING id"
            ),
            {"f": facility},
        ).scalar_one()
    engine.dispose()

    response = calls_client.get(f"/patients/{other_patient}/calls", headers=actor_headers)

    assert response.status_code == 404


def test_recent_calls_need_an_acting_user(
    calls_client: TestClient, registered_patient: dict[str, Any]
) -> None:
    patient_id = registered_patient["patient"]["id"]

    assert calls_client.get(f"/patients/{patient_id}/calls").status_code == 422


def test_patient_detail_loads_when_a_saved_turn_holds_a_plain_yes_no(
    calls_client: TestClient,
    migrated_db: str,
    registered_patient: dict[str, Any],
    actor_headers: dict[str, str],
) -> None:
    """Regression: a yes/no slot is saved as JSON ``true``; the detail used to 500
    ("Input should be a valid dictionary"), so the page sat on "Loading" forever."""
    call_id = _seed_call(migrated_db, registered_patient)
    engine = create_engine(migrated_db)
    with engine.begin() as conn:
        for sequence, value in enumerate(("true", "7", '"mild"', '{"pain": 5}'), start=1):
            conn.execute(
                text(
                    "INSERT INTO call_turns (call_id, sequence, node_id, normalised_value, "
                    "capture) VALUES (:c, :s, 'n', CAST(:v AS jsonb), 'value')"
                ),
                {"c": call_id, "s": sequence, "v": value},
            )
    engine.dispose()
    patient_id = registered_patient["patient"]["id"]

    response = calls_client.get(f"/dashboard/patients/{patient_id}", headers=actor_headers)

    assert response.status_code == 200, response.text
    turns = response.json()["call_history"][0]["turns"]
    assert [t["normalised_value"] for t in turns] == [True, 7, "mild", {"pain": 5}]


# --------------------------------------------------------------------------- #
# HttpCallDialer: the real client, against a mocked voice-runner
# --------------------------------------------------------------------------- #

_PATIENT = uuid.UUID(int=1)
_PROGRAMME = uuid.UUID(int=2)


def _dialer(handler: Any) -> HttpCallDialer:
    return HttpCallDialer(
        "http://127.0.0.1:8766/", client=httpx.Client(transport=httpx.MockTransport(handler))
    )


def test_http_dialer_posts_the_patient_and_programme_and_reads_the_call_id() -> None:
    seen: list[httpx.Request] = []
    call_id = uuid.uuid4()

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"call_id": str(call_id), "status": "calling"})

    dialed = _dialer(handler).start(patient_id=_PATIENT, programme_id=_PROGRAMME)

    assert dialed == DialedCall(call_id=call_id, status="calling")
    assert str(seen[0].url) == "http://127.0.0.1:8766/calls"
    assert json.loads(seen[0].content) == {
        "patient_id": str(_PATIENT),
        "programme_id": str(_PROGRAMME),
    }


@pytest.mark.parametrize(
    ("response", "status", "message"),
    [
        (httpx.Response(403, json={"detail": "not allowlisted"}), 403, "not allowlisted"),
        (httpx.Response(409, json={"detail": "already in progress"}), 409, "already in progress"),
        (httpx.Response(500, text="boom"), 500, "the call could not be placed"),
        (httpx.Response(500, json=["not", "a", "dict"]), 500, "the call could not be placed"),
        (httpx.Response(201, text="not json"), 502, "unreadable"),
        (httpx.Response(201, json={"call_id": "nope", "status": "calling"}), 502, "unreadable"),
    ],
)
def test_http_dialer_turns_a_bad_reply_into_a_refusal(
    response: httpx.Response, status: int, message: str
) -> None:
    with pytest.raises(CallRefusedError) as refused:
        _dialer(lambda request: response).start(patient_id=_PATIENT, programme_id=_PROGRAMME)

    assert refused.value.status_code == status
    assert message in str(refused.value)


def test_http_dialer_says_so_when_voice_runner_is_not_running() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(CallRefusedError) as refused:
        _dialer(handler).start(patient_id=_PATIENT, programme_id=_PROGRAMME)

    assert refused.value.status_code == 503
    assert "start-demo" in str(refused.value)


def test_the_default_dialer_targets_the_configured_voice_runner_url() -> None:
    from care_api.config import get_settings

    dialer = get_call_dialer()

    assert isinstance(dialer, HttpCallDialer)
    assert dialer._base_url == get_settings().voice_runner_url.rstrip("/")
