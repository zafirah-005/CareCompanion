"""Bhashini — stub. No credentials/pipeline wiring yet.

Bhashini's ASR pipeline API needs a separate model-discovery/pipeline-config
call before transcription (different shape from Sarvam's single endpoint).
Kept as a same-shaped ASRProvider so callers can already list it as a
provider and report it as skipped, rather than needing a code change once
real credentials show up.
"""

from __future__ import annotations

from pathlib import Path

from providers.asr.base import ASRProviderNotImplemented, TranscriptionResult


class BhashiniASRProvider:
    name = "bhashini"

    def __init__(self, user_id: str | None = None, api_key: str | None = None) -> None:
        self._user_id = user_id
        self._api_key = api_key

    def transcribe(self, audio_path: Path, *, language: str) -> TranscriptionResult:
        del audio_path, language
        raise ASRProviderNotImplemented(
            "Bhashini is a stub — no pipeline/model wiring yet. "
            "Implement BhashiniASRProvider.transcribe() when credentials land."
        )
