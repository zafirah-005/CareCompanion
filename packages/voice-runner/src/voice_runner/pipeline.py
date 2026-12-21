"""Assembles the real pipeline: transport in -> VAD -> Sarvam STT ->
dialogue-engine's flow graph (content resolved from content-service) -> Sarvam
TTS -> transport out.

The transport defaults to the local mic/speakers; the dev-only Twilio harness
(``voice_runner.twilio_call``) passes a websocket transport instead, at the
carrier's 8 kHz.
"""

from __future__ import annotations

import functools
import uuid
from dataclasses import dataclass

import aiohttp
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker, ProcessorUnusablePolicy
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.services.sarvam.tts import SarvamHttpTTSService
from pipecat.transcriptions.language import Language
from pipecat.transports.base_transport import BaseTransport
from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams
from sqlalchemy.orm import Session

from care_api.db.enums import LanguageCode
from dialogue_engine.checkin import CheckInKind, SymptomSpec
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.progress_summary import SummaryLine
from providers.asr.base import ASRProvider
from providers.asr.sarvam import LANGUAGE_TO_SARVAM_CODE
from voice_runner import persistence
from voice_runner.dialogue import DialogueGraphProcessor
from voice_runner.extraction import HeuristicSlotExtractor
from voice_runner.stt import SarvamSegmentedSTTService

#: Seconds of silence before the patient is considered done speaking. Pipecat's
#: default is 0.2 s, which on a phone line cuts a sentence at its first breath:
#: the segmented STT then gets 1-2 word fragments (seen on a real call, where
#: "three" arrived as separate "ते" / "अरे तीन" pieces) and each fragment burns a
#: re-ask. 0.8 s trades ~0.6 s of extra turn latency for whole utterances.
VAD_STOP_SECS = 0.8

#: The demo/first-cut symptom set for the morning check-in, matching the two
#: severity questions content_service.seed.symptoms actually ships
#: (symptom.pain.severity_0_10, symptom.breathlessness.severity_0_10). A real
#: patient's set comes from their care plan's symptoms_config (not built yet)
#: — this is what a --demo or not-yet-configured patient gets.
DEFAULT_SYMPTOMS: tuple[SymptomSpec, ...] = (
    SymptomSpec(symptom="pain", severity_prompt_key="symptom.pain.severity_0_10", ask_order=1),
    SymptomSpec(
        symptom="breathlessness",
        severity_prompt_key="symptom.breathlessness.severity_0_10",
        ask_order=2,
    ),
)


@dataclass(frozen=True)
class PipelineHandle:
    worker: PipelineWorker
    call_attempt_id: uuid.UUID


async def _retune_stt_language(
    language: SupportedLanguage, *, stt: SarvamSegmentedSTTService
) -> None:
    """Mid-call language switch (CV-11): keep STT on whatever language
    dialogue-engine's handshake or a switch settled on. TTS is not retuned
    here: DialogueGraphProcessor sends it an in-band TTSUpdateSettingsFrame,
    so speech already queued keeps the language it was queued in."""
    stt.set_transcription_language(language.value)


def build_pipeline(
    *,
    session: Session,
    asr_provider: ASRProvider,
    sarvam_api_key: str,
    aiohttp_session: aiohttp.ClientSession,
    patient_id: uuid.UUID,
    programme_id: uuid.UUID,
    patient_name: str,
    language: LanguageCode,
    environment: str,
    allow_draft_content: bool,
    symptoms: tuple[SymptomSpec, ...] = DEFAULT_SYMPTOMS,
    kind: CheckInKind = CheckInKind.MORNING,
    #: PR-01: the end-of-day summary lines to speak after the check-in graph
    #: completes — always empty for a morning call. The caller (once a real
    #: scheduler-to-voice-runner integration exists) computes these from
    #: care_api.services.progress.gather_daily_component_facts.
    summary_lines: tuple[SummaryLine, ...] = (),
    #: None = the local mic/speakers.
    transport: BaseTransport | None = None,
    #: An already-open CallAttempt (the Twilio harness opens it before dialling,
    #: so the carrier call id and a no-answer disposition have a row to land
    #: on). None = open one here.
    call_attempt_id: uuid.UUID | None = None,
    #: Pipeline in/out sample rate — 8000 for telephony. None = Pipecat's defaults.
    audio_sample_rate: int | None = None,
    #: CV-10: speak the keypad language menu on the handshake. Only where
    #: there is a keypad — the phone path, never the local mic.
    keypad_menu: bool = False,
    #: Phone path: stop the pipeline the moment the other end hangs up. Pipecat
    #: only raises ``on_client_disconnected``; without this the pipeline waits
    #: forever for audio that will never come and the call never ends.
    cancel_on_disconnect: bool = False,
) -> PipelineHandle:
    del patient_name  # no content key templates a patient name yet (dialogue-engine's graphs don't)
    if call_attempt_id is None:
        call_attempt_id = persistence.open_call_attempt(
            session,
            patient_id=patient_id,
            programme_id=programme_id,
            language=language,
            purpose=kind.value,
        ).id

    if transport is None:
        transport = LocalAudioTransport(
            LocalAudioTransportParams(audio_in_enabled=True, audio_out_enabled=True)
        )
    vad = VADProcessor(vad_analyzer=SileroVADAnalyzer(params=VADParams(stop_secs=VAD_STOP_SECS)))
    stt = SarvamSegmentedSTTService(provider=asr_provider, language=language.value)
    tts = SarvamHttpTTSService(
        api_key=sarvam_api_key,
        aiohttp_session=aiohttp_session,
        # Pipecat 1.8.1's hardcoded default ("bulbul:v2") is rejected by Sarvam's
        # live API as deprecated (verified against the real endpoint) — pin the
        # model Sarvam's error message names explicitly rather than trust the
        # library default.
        settings=SarvamHttpTTSService.Settings(
            language=Language(LANGUAGE_TO_SARVAM_CODE[language.value]), model="bulbul:v3"
        ),
    )

    dialogue = DialogueGraphProcessor(
        session=session,
        call_id=call_attempt_id,
        patient_id=patient_id,
        symptoms=symptoms,
        initial_language=SupportedLanguage(language.value),
        extractor=HeuristicSlotExtractor(),
        environment=environment,
        allow_draft_content=allow_draft_content,
        set_language=functools.partial(_retune_stt_language, stt=stt),
        kind=kind,
        summary_lines=summary_lines,
        keypad_menu=keypad_menu,
    )

    pipeline = Pipeline(
        [
            transport.input(),
            vad,
            stt,
            dialogue,
            tts,
            transport.output(),
        ]
    )
    params = PipelineParams(enable_metrics=True)
    if audio_sample_rate is not None:
        params = PipelineParams(
            enable_metrics=True,
            audio_in_sample_rate=audio_sample_rate,
            audio_out_sample_rate=audio_sample_rate,
        )
    worker = PipelineWorker(
        pipeline,
        params=params,
        processor_unusable_policy=ProcessorUnusablePolicy.END,
    )
    if cancel_on_disconnect:

        @transport.event_handler("on_client_disconnected")
        async def _on_hang_up(_transport: BaseTransport, _client: object) -> None:
            await worker.cancel(reason="the caller hung up")

    return PipelineHandle(worker=worker, call_attempt_id=call_attempt_id)
