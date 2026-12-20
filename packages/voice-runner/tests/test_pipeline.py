"""build_pipeline() builds and links the real pipeline graph — confirmed this
never touches a real mic or makes a network call at construction time (both are
lazy, deferred to when the worker actually runs). DB-backed: it opens a real
CallAttempt.
"""

from __future__ import annotations

import asyncio
import uuid

import aiohttp
import pytest
from pipecat.pipeline.worker import PipelineParams
from pipecat.services.sarvam.tts import SarvamHttpTTSService
from pipecat.services.settings import TTSSettings
from pipecat.transcriptions.language import Language
from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import LanguageCode
from care_api.db.models import CallAttempt, CareProgramme, Facility, Patient
from content_service.seed.symptoms import ITEMS as SYMPTOM_SEED_ITEMS
from dialogue_engine.checkin import CheckInKind
from dialogue_engine.language import SupportedLanguage
from providers.asr.sarvam import SarvamASRProvider
from voice_runner.dialogue import DialogueGraphProcessor
from voice_runner.pipeline import (
    DEFAULT_SYMPTOMS,
    PipelineHandle,
    _retune_stt_language,
    build_pipeline,
)
from voice_runner.stt import SarvamSegmentedSTTService


@pytest.fixture
def seeded_patient_and_programme(db_session: Session) -> tuple[uuid.UUID, uuid.UUID]:
    facility = Facility(name="Pipeline Test Clinic")
    db_session.add(facility)
    db_session.flush()
    patient = Patient(
        facility_id=facility.id,
        full_name="Pipeline Patient",
        phone_e164="+919000000004",
        preferred_language=LanguageCode.MARATHI,
    )
    db_session.add(patient)
    db_session.flush()
    programme = CareProgramme(patient_id=patient.id, starts_on="2026-09-01", ends_on="2026-10-01")
    db_session.add(programme)
    db_session.commit()
    return patient.id, programme.id


async def _build(db_session: Session, patient_id: uuid.UUID, programme_id: uuid.UUID) -> uuid.UUID:
    asr_provider = SarvamASRProvider("sk_fake_for_construction_only")
    async with aiohttp.ClientSession() as http_session:
        handle = build_pipeline(
            session=db_session,
            asr_provider=asr_provider,
            sarvam_api_key="sk_fake",
            aiohttp_session=http_session,
            patient_id=patient_id,
            programme_id=programme_id,
            patient_name="Pipeline Patient",
            language=LanguageCode.MARATHI,
            environment="development",
            allow_draft_content=True,
        )
    asr_provider.close()
    return handle.call_attempt_id


def test_build_pipeline_opens_a_call_attempt(
    db_session: Session, seeded_patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    patient_id, programme_id = seeded_patient_and_programme

    call_attempt_id = asyncio.run(_build(db_session, patient_id, programme_id))

    assert call_attempt_id is not None


def test_build_pipeline_opens_the_call_as_a_morning_checkin(
    db_session: Session, seeded_patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    """Replaces the Phase 1.5 stub purpose ("stub_checkin") — this is a real
    configured check-in kind now, not a walking-skeleton placeholder."""
    patient_id, programme_id = seeded_patient_and_programme

    call_attempt_id = asyncio.run(_build(db_session, patient_id, programme_id))

    purpose = db_session.execute(
        select(CallAttempt.purpose).where(CallAttempt.id == call_attempt_id)
    ).scalar_one()
    assert purpose == CheckInKind.MORNING.value


def test_default_symptoms_match_the_seeded_severity_content() -> None:
    """DEFAULT_SYMPTOMS' severity_prompt_keys must name real content-service
    seed keys (content_service.seed.symptoms) or every --demo call would end
    immediately with a missing-content error the moment it reaches a symptom."""
    seeded_keys = {item.key for item in SYMPTOM_SEED_ITEMS}
    assert {spec.severity_prompt_key for spec in DEFAULT_SYMPTOMS} <= seeded_keys


def test_retune_stt_language_updates_stt() -> None:
    """CV-11: a mid-call language switch retunes STT (what it feeds the ASR
    provider) directly."""
    provider = SarvamASRProvider("sk_fake_for_construction_only")
    stt = SarvamSegmentedSTTService(provider=provider, language="en")

    asyncio.run(_retune_stt_language(SupportedLanguage.HINDI, stt=stt))

    assert stt._language == "hi"
    provider.close()


def test_sarvam_tts_accepts_the_processors_provider_neutral_language_delta() -> None:
    """DialogueGraphProcessor retunes TTS in-band with a generic
    ``TTSSettings(language=...)`` delta, not a Sarvam-specific one — Sarvam's
    service must accept it and keep the pinned model."""

    async def scenario() -> None:
        async with aiohttp.ClientSession() as http_session:
            tts = SarvamHttpTTSService(
                api_key="sk_fake",
                aiohttp_session=http_session,
                settings=SarvamHttpTTSService.Settings(language=Language.MR_IN, model="bulbul:v3"),
            )
            await tts._update_settings(TTSSettings(language=Language.HI_IN))
            assert tts._settings.language == Language.HI_IN
            assert tts._settings.model == "bulbul:v3"

    asyncio.run(scenario())


def test_build_pipeline_reuses_a_given_call_attempt_transport_and_sample_rate() -> None:
    """The dev-only Twilio harness opens the CallAttempt before dialling and
    hands over a websocket transport at 8 kHz — build_pipeline must use all
    three as given (no second CallAttempt, no local mic). No DB needed: with a
    call_attempt_id, nothing here touches the session at construction time."""
    existing_id = uuid.uuid4()
    transport = LocalAudioTransport(
        LocalAudioTransportParams(audio_in_enabled=False, audio_out_enabled=False)
    )
    asr_provider = SarvamASRProvider("sk_fake_for_construction_only")

    async def scenario() -> PipelineHandle:
        async with aiohttp.ClientSession() as http_session:
            return build_pipeline(
                session=object(),  # type: ignore[arg-type]
                asr_provider=asr_provider,
                sarvam_api_key="sk_fake",
                aiohttp_session=http_session,
                patient_id=uuid.uuid4(),
                programme_id=uuid.uuid4(),
                patient_name="Pipeline Patient",
                language=LanguageCode.MARATHI,
                environment="development",
                allow_draft_content=True,
                transport=transport,
                call_attempt_id=existing_id,
                audio_sample_rate=8000,
                keypad_menu=True,
            )

    handle = asyncio.run(scenario())
    asr_provider.close()

    assert handle.call_attempt_id == existing_id
    assert handle.worker.params.audio_in_sample_rate == 8000
    assert handle.worker.params.audio_out_sample_rate == 8000
    linked = _all_processors(handle.worker.pipeline)
    assert transport.input() in linked  # the given transport, not a new local mic
    assert transport.output() in linked
    (dialogue,) = [p for p in linked if isinstance(p, DialogueGraphProcessor)]
    assert dialogue._keypad_menu is True


def _all_processors(processor: object) -> list[object]:
    children = getattr(processor, "processors", None)
    if not isinstance(children, list):
        return [processor]
    found: list[object] = [processor]
    for child in children:
        if child is not processor:
            found.extend(_all_processors(child))
    return found


def test_build_pipeline_keeps_pipecats_default_sample_rates_for_the_local_mic(
    db_session: Session, seeded_patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    patient_id, programme_id = seeded_patient_and_programme
    asr_provider = SarvamASRProvider("sk_fake_for_construction_only")

    async def scenario() -> PipelineHandle:
        async with aiohttp.ClientSession() as http_session:
            return build_pipeline(
                session=db_session,
                asr_provider=asr_provider,
                sarvam_api_key="sk_fake",
                aiohttp_session=http_session,
                patient_id=patient_id,
                programme_id=programme_id,
                patient_name="Pipeline Patient",
                language=LanguageCode.MARATHI,
                environment="development",
                allow_draft_content=True,
            )

    handle = asyncio.run(scenario())
    asr_provider.close()

    assert handle.worker.params.audio_in_sample_rate == PipelineParams().audio_in_sample_rate


def test_a_phone_pipeline_is_cancelled_when_the_caller_hangs_up(
    db_session: Session,
    seeded_patient_and_programme: tuple[uuid.UUID, uuid.UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pipecat only raises ``on_client_disconnected``; build_pipeline must turn
    it into a pipeline cancel, or a call the patient hung up on never ends."""
    from unittest.mock import AsyncMock, MagicMock

    from voice_runner.twilio_call import build_twilio_transport

    patient_id, programme_id = seeded_patient_and_programme

    async def scenario() -> AsyncMock:
        asr_provider = SarvamASRProvider("sk_fake_for_construction_only")
        try:
            async with aiohttp.ClientSession() as http_session:
                transport = build_twilio_transport(
                    MagicMock(),
                    stream_sid="MZ1",
                    call_sid="CA1",
                    account_sid="AC1",
                    auth_token="token",
                )
                handle = build_pipeline(
                    session=db_session,
                    asr_provider=asr_provider,
                    sarvam_api_key="sk_fake",
                    aiohttp_session=http_session,
                    patient_id=patient_id,
                    programme_id=programme_id,
                    patient_name="Pipeline Patient",
                    language=LanguageCode.MARATHI,
                    environment="development",
                    allow_draft_content=True,
                    transport=transport,
                    cancel_on_disconnect=True,
                )
                cancel = AsyncMock()
                monkeypatch.setattr(handle.worker, "cancel", cancel)
                await transport._call_event_handler("on_client_disconnected", MagicMock())
                return cancel
        finally:
            asr_provider.close()

    cancel = asyncio.run(scenario())

    cancel.assert_awaited_once()
