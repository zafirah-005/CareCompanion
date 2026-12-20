"""The dev-only call service: refusals happen before anything is dialled, an
accepted call is owned from dial to hang-up, and the control app maps a refusal
to an HTTP status. Fake carrier and fake pipeline runner — no network, no
Twilio; the database is real (care_system, like the production service).
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import WebSocket
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from care_api.db import make_engine, make_session_factory
from care_api.db.enums import CallDisposition, LanguageCode, ProgrammeStatus
from care_api.db.models import CallAttempt, CallTurn, CareProgramme, Facility, Patient
from providers.carrier.base import CarrierProviderError
from voice_runner import persistence
from voice_runner.call_service import (
    CallRefused,
    CallService,
    CallStarted,
    create_control_app,
)
from voice_runner.config import Settings as VoiceRunnerSettings
from voice_runner.twilio_server import CallRegistry

_PUBLIC = "https://abcd.ngrok-free.app"
_PATIENT_PHONE = "+919800000001"
_CALL_SID = "CA0000000000000000000000000000001"


class _FakeCarrier:
    def __init__(self, *, allowed: set[str], error: bool = False) -> None:
        self._allowed = allowed
        self._error = error
        self.dialled: list[tuple[str, str]] = []
        self.status_urls: list[str | None] = []

    def allows(self, to_number: str) -> bool:
        return to_number in self._allowed

    def place_call(
        self,
        to_number: str,
        *,
        on_answer_webhook_url: str,
        status_callback_url: str | None = None,
    ) -> str:
        self.status_urls.append(status_callback_url)
        if self._error:
            raise CarrierProviderError("Twilio returned HTTP 400")
        self.dialled.append((to_number, on_answer_webhook_url))
        return _CALL_SID


def _settings(**overrides: str | None) -> VoiceRunnerSettings:
    values: dict[str, str | None] = {
        "sarvam_api_key": "sk_test",
        "twilio_account_sid": "AC00000000000000000000000000000000",
        "twilio_auth_token": "test_auth_token",
        "twilio_from_number": "+15005550006",
        "twilio_allowed_to_numbers": _PATIENT_PHONE,
        "public_webhook_base_url": _PUBLIC,
    }
    values.update(overrides)
    return VoiceRunnerSettings(_env_file=None, **values)  # type: ignore[call-arg]


@pytest.fixture
def session_factory(migrated_db: str, system_url: str) -> Iterator[sessionmaker[Session]]:
    del migrated_db
    engine = make_engine(system_url)
    yield make_session_factory(engine)
    engine.dispose()


@pytest.fixture
def patient_and_programme(
    session_factory: sessionmaker[Session],
) -> tuple[uuid.UUID, uuid.UUID]:
    with session_factory() as session:
        facility = Facility(name="Call Service Clinic")
        session.add(facility)
        session.flush()
        patient = Patient(
            facility_id=facility.id,
            full_name="Asha Patil",
            phone_e164=_PATIENT_PHONE,
            preferred_language=LanguageCode.MARATHI,
        )
        session.add(patient)
        session.flush()
        programme = CareProgramme(
            patient_id=patient.id,
            starts_on="2026-09-01",
            ends_on="2026-10-01",
            status=ProgrammeStatus.ACTIVE,
        )
        session.add(programme)
        session.commit()
        return patient.id, programme.id


def _service(
    session_factory: sessionmaker[Session],
    carrier: _FakeCarrier | None,
    *,
    registry: CallRegistry | None = None,
    settings: VoiceRunnerSettings | None = None,
    stream_runner: Any = None,
    answer_timeout_s: float = 5.0,
) -> tuple[CallService, CallRegistry]:
    registry = registry or CallRegistry()
    service = CallService(
        carrier=carrier,
        registry=registry,
        settings=settings or _settings(),
        care_api_settings=SimpleNamespace(environment="development"),  # type: ignore[arg-type]
        content_settings=SimpleNamespace(allow_draft_content=True),  # type: ignore[arg-type]
        session_factory=session_factory,
        stream_runner=stream_runner,
        answer_timeout_s=answer_timeout_s,
    )
    return service, registry


def _attempts(session_factory: sessionmaker[Session], patient_id: uuid.UUID) -> list[CallAttempt]:
    with session_factory() as session:
        return list(
            session.scalars(select(CallAttempt).where(CallAttempt.patient_id == patient_id)).all()
        )


async def _answer(registry: CallRegistry, websocket: WebSocket | None = None) -> None:
    """What Twilio's media stream arriving does: hands the socket to the call."""
    registered = registry.by_call_sid(_CALL_SID)
    assert registered is not None
    await registered.on_stream(websocket, "MZ1", _CALL_SID)  # type: ignore[arg-type]


def test_a_call_is_placed_to_the_patients_number_and_owned_until_hang_up(
    session_factory: sessionmaker[Session], patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    patient_id, programme_id = patient_and_programme
    carrier = _FakeCarrier(allowed={_PATIENT_PHONE})

    async def stream_runner(
        websocket: WebSocket, stream_sid: str, call_sid: str, call: CallAttempt, session: Session
    ) -> None:
        del websocket, stream_sid, call_sid
        # The pipeline would speak the closing line last.
        persistence.record_turn(session, call_id=call.id, sequence=1, node_id="closing")

    service, registry = _service(session_factory, carrier, stream_runner=stream_runner)

    async def scenario() -> CallStarted:
        started = await service.start_call(patient_id=patient_id, programme_id=programme_id)
        await _answer(registry)
        await service.wait_for_calls()
        return started

    started = asyncio.run(scenario())

    assert started.status == "calling"
    assert started.carrier_call_id == _CALL_SID
    assert carrier.dialled == [(_PATIENT_PHONE, f"{_PUBLIC}/carrier/twilio/answer")]
    assert carrier.status_urls == [f"{_PUBLIC}/carrier/twilio/status"]
    [attempt] = _attempts(session_factory, patient_id)
    assert attempt.id == started.call_id
    assert attempt.carrier_call_id == _CALL_SID
    assert attempt.language_used is LanguageCode.MARATHI
    assert attempt.disposition is CallDisposition.COMPLETED
    assert attempt.ended_at is not None


def test_a_call_that_is_never_answered_is_recorded_no_answer(
    session_factory: sessionmaker[Session], patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    patient_id, programme_id = patient_and_programme
    service, registry = _service(
        session_factory, _FakeCarrier(allowed={_PATIENT_PHONE}), answer_timeout_s=0.05
    )

    async def scenario() -> None:
        await service.start_call(patient_id=patient_id, programme_id=programme_id)
        await service.wait_for_calls()

    asyncio.run(scenario())

    [attempt] = _attempts(session_factory, patient_id)
    assert attempt.disposition is CallDisposition.NO_ANSWER
    assert attempt.ended_at is not None
    assert registry.by_call_sid(_CALL_SID) is None  # nothing left to answer a late webhook


def test_a_number_that_is_not_allowlisted_is_refused_before_any_attempt_exists(
    session_factory: sessionmaker[Session], patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    patient_id, programme_id = patient_and_programme
    carrier = _FakeCarrier(allowed=set())
    service, _ = _service(session_factory, carrier)

    with pytest.raises(CallRefused) as refused:
        asyncio.run(service.start_call(patient_id=patient_id, programme_id=programme_id))

    assert refused.value.status_code == 403
    assert "TWILIO_ALLOWED_TO_NUMBERS" in refused.value.message
    assert _PATIENT_PHONE not in refused.value.message  # never echo the number
    assert carrier.dialled == []
    assert _attempts(session_factory, patient_id) == []


def test_a_programme_that_is_not_active_is_refused(
    session_factory: sessionmaker[Session], patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    patient_id, programme_id = patient_and_programme
    with session_factory() as session:
        programme = session.get(CareProgramme, programme_id)
        assert programme is not None
        programme.status = ProgrammeStatus.PAUSED
        session.commit()
    service, _ = _service(session_factory, _FakeCarrier(allowed={_PATIENT_PHONE}))

    with pytest.raises(CallRefused) as refused:
        asyncio.run(service.start_call(patient_id=patient_id, programme_id=programme_id))

    assert refused.value.status_code == 409
    assert _attempts(session_factory, patient_id) == []


def test_an_unknown_patient_or_a_mismatched_programme_is_refused(
    session_factory: sessionmaker[Session], patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    patient_id, programme_id = patient_and_programme
    service, _ = _service(session_factory, _FakeCarrier(allowed={_PATIENT_PHONE}))

    for patient, programme in (
        (uuid.uuid4(), programme_id),
        (patient_id, uuid.uuid4()),
    ):
        with pytest.raises(CallRefused) as refused:
            asyncio.run(service.start_call(patient_id=patient, programme_id=programme))
        assert refused.value.status_code == 404


def test_a_service_missing_its_settings_says_which_ones(
    session_factory: sessionmaker[Session], patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    patient_id, programme_id = patient_and_programme
    service, _ = _service(
        session_factory,
        _FakeCarrier(allowed={_PATIENT_PHONE}),
        settings=_settings(public_webhook_base_url=None, twilio_allowed_to_numbers=None),
    )

    assert service.missing_settings() == [
        "TWILIO_ALLOWED_TO_NUMBERS",
        "PUBLIC_WEBHOOK_BASE_URL (https)",
    ]
    with pytest.raises(CallRefused) as refused:
        asyncio.run(service.start_call(patient_id=patient_id, programme_id=programme_id))
    assert refused.value.status_code == 503
    assert "PUBLIC_WEBHOOK_BASE_URL" in refused.value.message


def test_a_service_with_no_carrier_refuses(
    session_factory: sessionmaker[Session], patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    patient_id, programme_id = patient_and_programme
    service, _ = _service(session_factory, None)

    with pytest.raises(CallRefused) as refused:
        asyncio.run(service.start_call(patient_id=patient_id, programme_id=programme_id))
    assert refused.value.status_code == 503


def test_a_second_call_to_the_same_patient_is_refused_while_one_is_in_flight(
    session_factory: sessionmaker[Session], patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    patient_id, programme_id = patient_and_programme
    carrier = _FakeCarrier(allowed={_PATIENT_PHONE})
    service, _ = _service(session_factory, carrier, answer_timeout_s=0.2)

    async def scenario() -> int:
        await service.start_call(patient_id=patient_id, programme_id=programme_id)
        with pytest.raises(CallRefused) as refused:
            await service.start_call(patient_id=patient_id, programme_id=programme_id)
        await service.wait_for_calls()
        # Once the first call is over, the patient can be called again.
        await service.start_call(patient_id=patient_id, programme_id=programme_id)
        await service.wait_for_calls()
        return refused.value.status_code

    assert asyncio.run(scenario()) == 409
    assert len(carrier.dialled) == 2


def test_a_carrier_refusal_is_recorded_unreachable_and_frees_the_patient(
    session_factory: sessionmaker[Session], patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    patient_id, programme_id = patient_and_programme
    service, registry = _service(
        session_factory, _FakeCarrier(allowed={_PATIENT_PHONE}, error=True)
    )

    with pytest.raises(CallRefused) as refused:
        asyncio.run(service.start_call(patient_id=patient_id, programme_id=programme_id))

    assert refused.value.status_code == 502
    [attempt] = _attempts(session_factory, patient_id)
    assert attempt.disposition is CallDisposition.UNREACHABLE  # CM-07
    assert attempt.ended_at is not None
    assert registry.by_call_sid(_CALL_SID) is None
    with session_factory() as session:
        assert session.scalars(select(CallTurn)).all() == []


def test_a_pipeline_that_stops_after_an_answer_is_recorded_partial(
    session_factory: sessionmaker[Session], patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    patient_id, programme_id = patient_and_programme

    async def stream_runner(
        websocket: WebSocket, stream_sid: str, call_sid: str, call: CallAttempt, session: Session
    ) -> None:
        del websocket, stream_sid, call_sid
        persistence.record_turn(
            session,
            call_id=call.id,
            sequence=1,
            node_id="symptom.pain.severity",
            raw_asr="seven",
        )

    service, registry = _service(
        session_factory, _FakeCarrier(allowed={_PATIENT_PHONE}), stream_runner=stream_runner
    )

    async def scenario() -> None:
        await service.start_call(patient_id=patient_id, programme_id=programme_id)
        await _answer(registry)
        await service.wait_for_calls()

    asyncio.run(scenario())

    [attempt] = _attempts(session_factory, patient_id)
    assert attempt.disposition is CallDisposition.PARTIAL


# --------------------------------------------------------------------------- #
# The control app: no database needed
# --------------------------------------------------------------------------- #


class _StubService:
    def __init__(self, *, refuse: CallRefused | None = None, missing: list[str] | None = None):
        self._refuse = refuse
        self._missing = missing or []

    def missing_settings(self) -> list[str]:
        return self._missing

    async def start_call(self, *, patient_id: uuid.UUID, programme_id: uuid.UUID) -> CallStarted:
        del patient_id, programme_id
        if self._refuse is not None:
            raise self._refuse
        return CallStarted(call_id=uuid.UUID(int=7), carrier_call_id=_CALL_SID, status="calling")


def _control(service: _StubService) -> TestClient:
    return TestClient(create_control_app(service))  # type: ignore[arg-type]


_BODY = {"patient_id": str(uuid.UUID(int=1)), "programme_id": str(uuid.UUID(int=2))}


def test_control_app_starts_a_call() -> None:
    response = _control(_StubService()).post("/calls", json=_BODY)

    assert response.status_code == 201
    assert response.json() == {
        "call_id": str(uuid.UUID(int=7)),
        "carrier_call_id": _CALL_SID,
        "status": "calling",
    }


def test_control_app_reports_a_refusal_with_its_status_and_message() -> None:
    refusal = CallRefused(403, "number not allowlisted")

    response = _control(_StubService(refuse=refusal)).post("/calls", json=_BODY)

    assert response.status_code == 403
    assert response.json() == {"detail": "number not allowlisted"}


def test_control_app_rejects_a_malformed_body() -> None:
    assert _control(_StubService()).post("/calls", json={"patient_id": "nope"}).status_code == 422


def test_control_app_health_names_what_is_missing() -> None:
    assert _control(_StubService(missing=["SARVAM_API_KEY"])).get("/healthz").json() == {
        "ready": False,
        "missing": ["SARVAM_API_KEY"],
    }
    assert _control(_StubService()).get("/healthz").json() == {"ready": True, "missing": []}


def test_control_app_cannot_be_reached_through_the_public_app() -> None:
    """The tunnel only ever forwards the public app, which has no /calls."""
    from voice_runner.twilio_server import create_registry_app

    public = TestClient(
        create_registry_app(auth_token="t", public_base_url=_PUBLIC, registry=CallRegistry())
    )
    assert public.post("/calls", json=_BODY).status_code == 404


# --------------------------------------------------------------------------- #
# The real stream runner, with the pipeline itself faked
# --------------------------------------------------------------------------- #


class _FakeASR:
    closed = False

    def __init__(self, api_key: str) -> None:
        assert api_key == "sk_test"

    def close(self) -> None:
        type(self).closed = True


class _FakeWorkerRunner:
    ran = False

    def __init__(self, *, handle_sigint: bool) -> None:
        assert handle_sigint is False  # uvicorn owns signals in this process

    async def add_workers(self, worker: object) -> None:
        del worker

    async def run(self) -> None:
        type(self).ran = True


def test_the_real_stream_runner_builds_the_telephony_pipeline_for_this_patients_call(
    session_factory: sessionmaker[Session],
    patient_and_programme: tuple[uuid.UUID, uuid.UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from voice_runner import call_service
    from voice_runner.pipeline import PipelineHandle

    patient_id, programme_id = patient_and_programme
    seen: dict[str, Any] = {}

    def fake_build_pipeline(**kwargs: Any) -> PipelineHandle:
        seen["pipeline"] = kwargs
        return PipelineHandle(worker=object(), call_attempt_id=kwargs["call_attempt_id"])  # type: ignore[arg-type]

    def fake_transport(websocket: object, **kwargs: str) -> str:
        seen["transport"] = (websocket, kwargs)
        return "transport"

    monkeypatch.setattr(call_service, "build_pipeline", fake_build_pipeline)
    monkeypatch.setattr(call_service, "build_twilio_transport", fake_transport)
    monkeypatch.setattr(call_service, "SarvamASRProvider", _FakeASR)
    monkeypatch.setattr(call_service, "WorkerRunner", _FakeWorkerRunner)
    service, _ = _service(session_factory, _FakeCarrier(allowed={_PATIENT_PHONE}))

    async def scenario() -> None:
        with session_factory() as session:
            call = persistence.open_call_attempt(
                session,
                patient_id=patient_id,
                programme_id=programme_id,
                language=LanguageCode.MARATHI,
            )
            await service._run_twilio_pipeline(  # type: ignore[arg-type]
                "websocket", "MZ1", _CALL_SID, call, session
            )
            seen["call_id"] = call.id

    asyncio.run(scenario())

    kwargs = seen["pipeline"]
    assert kwargs["patient_id"] == patient_id
    assert kwargs["programme_id"] == programme_id
    assert kwargs["patient_name"] == "Asha Patil"
    assert kwargs["language"] is LanguageCode.MARATHI
    assert kwargs["call_attempt_id"] == seen["call_id"]
    assert kwargs["audio_sample_rate"] == 8000
    assert kwargs["keypad_menu"] is True
    assert kwargs["transport"] == "transport"
    assert seen["transport"] == (
        "websocket",
        {
            "stream_sid": "MZ1",
            "call_sid": _CALL_SID,
            "account_sid": "AC00000000000000000000000000000000",
            "auth_token": "test_auth_token",
        },
    )
    assert _FakeWorkerRunner.ran
    assert _FakeASR.closed  # released even though nothing went wrong here


# --------------------------------------------------------------------------- #
# A call that ends for any reason gets a final status
# --------------------------------------------------------------------------- #


def test_a_patient_hanging_up_mid_call_ends_it_partial_and_keeps_the_answers(
    session_factory: sessionmaker[Session], patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    """Twilio's 'completed' status stops a pipeline that is still waiting for audio."""
    patient_id, programme_id = patient_and_programme

    async def stream_runner(
        websocket: WebSocket, stream_sid: str, call_sid: str, call: CallAttempt, session: Session
    ) -> None:
        del websocket, stream_sid, call_sid
        persistence.record_turn(
            session, call_id=call.id, sequence=1, node_id="symptom.pain.severity", raw_asr="seven"
        )
        await asyncio.sleep(3600)  # the pipeline never notices the hang-up

    service, registry = _service(
        session_factory, _FakeCarrier(allowed={_PATIENT_PHONE}), stream_runner=stream_runner
    )

    async def scenario() -> None:
        await service.start_call(patient_id=patient_id, programme_id=programme_id)
        stream = asyncio.ensure_future(_answer(registry))
        await asyncio.sleep(0.1)
        registered = registry.by_call_sid(_CALL_SID)
        assert registered is not None and registered.on_status is not None
        await registered.on_status("completed")
        await asyncio.wait_for(stream, timeout=5)
        await asyncio.wait_for(service.wait_for_calls(), timeout=5)

    asyncio.run(scenario())

    [attempt] = _attempts(session_factory, patient_id)
    assert attempt.disposition is CallDisposition.PARTIAL
    assert attempt.ended_at is not None
    with session_factory() as session:
        assert session.scalars(select(CallTurn).where(CallTurn.call_id == attempt.id)).all()


def test_a_hang_up_before_any_answer_ends_it_disconnected(
    session_factory: sessionmaker[Session], patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    patient_id, programme_id = patient_and_programme

    async def stream_runner(*_args: Any) -> None:
        await asyncio.sleep(3600)

    service, registry = _service(
        session_factory, _FakeCarrier(allowed={_PATIENT_PHONE}), stream_runner=stream_runner
    )

    async def scenario() -> None:
        await service.start_call(patient_id=patient_id, programme_id=programme_id)
        stream = asyncio.ensure_future(_answer(registry))
        await asyncio.sleep(0.1)
        registered = registry.by_call_sid(_CALL_SID)
        assert registered is not None and registered.on_status is not None
        await registered.on_status("completed")
        await asyncio.wait_for(stream, timeout=5)
        await asyncio.wait_for(service.wait_for_calls(), timeout=5)

    asyncio.run(scenario())

    [attempt] = _attempts(session_factory, patient_id)
    assert attempt.disposition is CallDisposition.DISCONNECTED
    assert attempt.ended_at is not None


@pytest.mark.parametrize(
    ("twilio_status", "expected"),
    [
        ("busy", CallDisposition.NO_ANSWER),
        ("no-answer", CallDisposition.NO_ANSWER),
        ("failed", CallDisposition.UNREACHABLE),
        ("canceled", CallDisposition.UNREACHABLE),
    ],
)
def test_a_call_twilio_says_never_connected_is_ended_at_once(
    session_factory: sessionmaker[Session],
    patient_and_programme: tuple[uuid.UUID, uuid.UUID],
    twilio_status: str,
    expected: CallDisposition,
) -> None:
    patient_id, programme_id = patient_and_programme
    service, registry = _service(
        session_factory, _FakeCarrier(allowed={_PATIENT_PHONE}), answer_timeout_s=60
    )

    async def scenario() -> None:
        await service.start_call(patient_id=patient_id, programme_id=programme_id)
        registered = registry.by_call_sid(_CALL_SID)
        assert registered is not None and registered.on_status is not None
        await registered.on_status("ringing")  # not an ending: ignored
        await registered.on_status(twilio_status)
        await asyncio.wait_for(service.wait_for_calls(), timeout=5)

    asyncio.run(scenario())

    [attempt] = _attempts(session_factory, patient_id)
    assert attempt.disposition is expected
    assert attempt.ended_at is not None


def test_a_call_still_open_after_the_time_cap_is_cut_off_disconnected(
    session_factory: sessionmaker[Session], patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    patient_id, programme_id = patient_and_programme

    async def stream_runner(*_args: Any) -> None:
        await asyncio.sleep(3600)

    registry = CallRegistry()
    service = CallService(
        carrier=_FakeCarrier(allowed={_PATIENT_PHONE}),
        registry=registry,
        settings=_settings(),
        care_api_settings=SimpleNamespace(environment="development"),  # type: ignore[arg-type]
        content_settings=SimpleNamespace(allow_draft_content=True),  # type: ignore[arg-type]
        session_factory=session_factory,
        stream_runner=stream_runner,
        max_call_s=0.2,
    )

    async def scenario() -> None:
        await service.start_call(patient_id=patient_id, programme_id=programme_id)
        stream = asyncio.ensure_future(_answer(registry))
        await asyncio.wait_for(service.wait_for_calls(), timeout=5)
        await asyncio.wait_for(stream, timeout=5)

    asyncio.run(scenario())

    [attempt] = _attempts(session_factory, patient_id)
    assert attempt.disposition is CallDisposition.DISCONNECTED
    assert attempt.ended_at is not None


def test_waiting_for_calls_with_none_in_flight_returns_at_once(
    session_factory: sessionmaker[Session],
) -> None:
    service, _registry = _service(session_factory, None)

    asyncio.run(service.wait_for_calls())
