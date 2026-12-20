"""cli.py's orchestration (argument parsing, patient resolution, session/engine
lifecycle), tested against the real database. ``build_pipeline`` and
``WorkerRunner`` are faked for the success-path test — this walking skeleton's
real end-to-end proof is running it live against a mic (see README.md), not a
mocked unit test of the Pipecat/network wiring itself.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import LanguageCode
from care_api.db.models import CallAttempt, CareProgramme, Facility, Patient
from content_service.items import get_content_item_by_key
from voice_runner import cli, persistence
from voice_runner.pipeline import PipelineHandle


class _FakeSettings:
    def __init__(self, sarvam_api_key: str | None) -> None:
        self.sarvam_api_key = sarvam_api_key


class _FakeWorker:
    pass


class _FakeWorkerRunner:
    def __init__(self, *, handle_sigint: bool) -> None:
        self.handle_sigint = handle_sigint

    async def add_workers(self, worker: object) -> None:
        del worker

    async def run(self) -> None:
        return None


def test_build_arg_parser_defaults() -> None:
    args = cli._build_arg_parser().parse_args([])
    assert args.demo is False
    assert args.patient_id is None
    assert args.programme_id is None
    assert args.language is None


def test_main_exits_when_sarvam_key_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        cli, "get_voice_runner_settings", lambda: _FakeSettings(sarvam_api_key=None)
    )
    assert cli.main([]) == 1


def test_main_requires_demo_or_both_ids(monkeypatch: pytest.MonkeyPatch, migrated_db: str) -> None:
    del migrated_db
    monkeypatch.setattr(cli, "get_voice_runner_settings", lambda: _FakeSettings("sk_test"))
    assert cli.main([]) == 1


def test_main_reports_an_unknown_patient(monkeypatch: pytest.MonkeyPatch, migrated_db: str) -> None:
    del migrated_db
    monkeypatch.setattr(cli, "get_voice_runner_settings", lambda: _FakeSettings("sk_test"))
    exit_code = cli.main(["--patient-id", str(uuid.uuid4()), "--programme-id", str(uuid.uuid4())])
    assert exit_code == 1


def test_main_runs_the_demo_flow_with_a_faked_pipeline(
    monkeypatch: pytest.MonkeyPatch, migrated_db: str, db_session: Session
) -> None:
    monkeypatch.setattr(cli, "get_voice_runner_settings", lambda: _FakeSettings("sk_test"))
    monkeypatch.setattr(cli, "WorkerRunner", _FakeWorkerRunner)

    def fake_build_pipeline(
        *, session: Session, patient_id: uuid.UUID, programme_id: uuid.UUID, **kwargs: Any
    ) -> PipelineHandle:
        del kwargs
        # Reuses the real persistence call — proves _run() really does open and
        # (after WorkerRunner "finishes") close a CallAttempt, without needing a
        # real mic or a real Sarvam TTS/websocket connection.
        attempt = persistence.open_call_attempt(
            session, patient_id=patient_id, programme_id=programme_id, language=LanguageCode.HINDI
        )
        return PipelineHandle(worker=_FakeWorker(), call_attempt_id=attempt.id)

    monkeypatch.setattr(cli, "build_pipeline", fake_build_pipeline)

    exit_code = cli.main(["--demo", "--language", "hi"])

    assert exit_code == 0
    call = db_session.execute(
        select(CallAttempt).where(CallAttempt.language_used == LanguageCode.HINDI)
    ).scalar_one()
    assert call.ended_at is not None  # close_call_attempt ran after the fake "call"


def test_main_seeds_the_content_library_before_building_the_pipeline(
    monkeypatch: pytest.MonkeyPatch, migrated_db: str, db_session: Session
) -> None:
    """A fresh dev database has no content rows (migrations create the schema,
    not the rows) — _run() must seed the approved-content library itself, or
    content_service.resolution.resolve_for_speech raises for every prompt the
    real pipeline tries to speak (only build_pipeline is faked here, so this
    doesn't exercise resolution directly; it just proves the rows exist for it
    to find)."""
    monkeypatch.setattr(cli, "get_voice_runner_settings", lambda: _FakeSettings("sk_test"))
    monkeypatch.setattr(cli, "WorkerRunner", _FakeWorkerRunner)

    def fake_build_pipeline(
        *, session: Session, patient_id: uuid.UUID, programme_id: uuid.UUID, **kwargs: Any
    ) -> PipelineHandle:
        del kwargs
        attempt = persistence.open_call_attempt(
            session, patient_id=patient_id, programme_id=programme_id, language=LanguageCode.ENGLISH
        )
        return PipelineHandle(worker=_FakeWorker(), call_attempt_id=attempt.id)

    monkeypatch.setattr(cli, "build_pipeline", fake_build_pipeline)

    assert get_content_item_by_key(db_session, "greeting.checkin_opening") is None

    exit_code = cli.main(["--demo", "--language", "en"])

    assert exit_code == 0
    db_session.expire_all()
    assert get_content_item_by_key(db_session, "greeting.checkin_opening") is not None


def test_main_runs_with_an_explicit_patient_and_programme_id(
    monkeypatch: pytest.MonkeyPatch, migrated_db: str, db_session: Session
) -> None:
    """Covers the non-`--demo` success path: an already-onboarded patient,
    resolved by id, with no `--language` override (falls back to the
    patient's own preferred_language)."""
    facility = Facility(name="CLI Test Clinic")
    db_session.add(facility)
    db_session.flush()
    patient = Patient(
        facility_id=facility.id,
        full_name="Existing Patient",
        phone_e164="+919000000005",
        preferred_language=LanguageCode.ENGLISH,
    )
    db_session.add(patient)
    db_session.flush()
    programme = CareProgramme(patient_id=patient.id, starts_on="2026-09-01", ends_on="2026-10-01")
    db_session.add(programme)
    db_session.commit()

    monkeypatch.setattr(cli, "get_voice_runner_settings", lambda: _FakeSettings("sk_test"))
    monkeypatch.setattr(cli, "WorkerRunner", _FakeWorkerRunner)

    def fake_build_pipeline(
        *,
        session: Session,
        patient_id: uuid.UUID,
        programme_id: uuid.UUID,
        language: LanguageCode,
        **kwargs: Any,
    ) -> PipelineHandle:
        del kwargs
        attempt = persistence.open_call_attempt(
            session, patient_id=patient_id, programme_id=programme_id, language=language
        )
        return PipelineHandle(worker=_FakeWorker(), call_attempt_id=attempt.id)

    monkeypatch.setattr(cli, "build_pipeline", fake_build_pipeline)

    exit_code = cli.main(["--patient-id", str(patient.id), "--programme-id", str(programme.id)])

    assert exit_code == 0
    call = db_session.execute(
        select(CallAttempt).where(CallAttempt.patient_id == patient.id)
    ).scalar_one()
    # No --language flag was given, so the patient's own preferred_language was used.
    assert call.language_used == LanguageCode.ENGLISH
    assert call.ended_at is not None
