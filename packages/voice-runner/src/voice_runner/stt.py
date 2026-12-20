"""Wraps ``providers.asr.SarvamASRProvider`` (the bake-off's batch REST client,
proven against the real Sarvam API — see scripts/bakeoff) as a Pipecat
``SegmentedSTTService``.

``SegmentedSTTService`` buffers audio between VAD start/stop and hands the
whole utterance to :meth:`run_stt` as one WAV file — exactly the batch shape
``SarvamASRProvider`` already speaks. This is not real streaming ASR (no
interim results); that trade-off is fine for a hardcoded, one-question stub
dialogue turn, and it means voice-runner reuses the *same* Sarvam client the
bake-off already validated instead of building a second, unverified
streaming integration.
"""

from __future__ import annotations

import asyncio
import tempfile
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

from pipecat.frames.frames import ErrorFrame, Frame, TranscriptionFrame
from pipecat.services.settings import STTSettings
from pipecat.services.stt_service import SegmentedSTTService
from pipecat.utils.time import time_now_iso8601

from providers.asr.base import ASRProvider, ASRProviderError


class SarvamSegmentedSTTService(SegmentedSTTService):
    def __init__(self, *, provider: ASRProvider, language: str, **kwargs: Any) -> None:
        # `language` drives providers.asr.SarvamASRProvider.transcribe() directly
        # (below), not Pipecat's own settings-based model/language switching —
        # both fields are unsupported here, so they're explicitly None rather
        # than left NOT_GIVEN (which the framework logs as a startup warning).
        super().__init__(settings=STTSettings(model=None, language=None), **kwargs)
        self._provider = provider
        self._language = language

    def set_transcription_language(self, language: str) -> None:
        """Mid-call language switch (CV-11): ``run_stt`` reads ``self._language``
        directly rather than the base ``STTService``'s settings object (see the
        constructor comment), so it needs its own setter rather than the
        deprecated ``STTService.set_language``/``STTUpdateSettingsFrame`` path
        (also: overriding ``set_language`` itself would collide with that
        deprecated method's own, incompatible signature)."""
        self._language = language

    async def run_stt(self, audio: bytes) -> AsyncGenerator[Frame, None]:
        await self.start_processing_metrics()

        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_file:
                tmp_file.write(audio)
                tmp_path = Path(tmp_file.name)
            result = await asyncio.to_thread(
                self._provider.transcribe, tmp_path, language=self._language
            )
        except ASRProviderError as exc:
            await self.stop_processing_metrics()
            yield ErrorFrame(f"Sarvam STT failed: {exc}")
            return
        finally:
            # The False path (tmp_path still None) IS exercised by
            # test_a_failure_creating_the_temp_file_...; coverage.py's tracer
            # just doesn't record this arc for an async generator that raises
            # before its first `yield`.
            if tmp_path is not None:  # pragma: no branch
                tmp_path.unlink(missing_ok=True)

        await self.stop_processing_metrics()

        if result.transcript:
            yield TranscriptionFrame(result.transcript, "", time_now_iso8601(), None)
