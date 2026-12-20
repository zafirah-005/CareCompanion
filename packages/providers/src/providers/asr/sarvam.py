"""Sarvam speech-to-text — POST https://api.sarvam.ai/speech-to-text.

Contract (docs.sarvam.ai, checked 2026-08-31): multipart form with the audio
under ``file``, ``language_code`` in BCP-47 (``mr-IN`` / ``hi-IN`` / ``en-IN``),
auth via the ``api-subscription-key`` header (never a bearer token). Response
JSON has ``transcript``, ``request_id``, and the detected ``language_code``.
The model is pinned explicitly (default ``saaras:v3``) rather than left to
Sarvam's own default, so a caller's results stay reproducible if their default
model changes later.

Batch/REST, not streaming: one whole-file POST per call. That is exactly what
the bake-off needs (transcribe a recorded file) and what voice-runner's
``SarvamSegmentedSTTService`` needs (one call per VAD-detected utterance) — see
``packages/voice-runner/src/voice_runner/stt.py``.
"""

from __future__ import annotations

import time
from pathlib import Path

import httpx

from providers.asr.base import ASRProviderError, TranscriptionResult

SARVAM_STT_URL = "https://api.sarvam.ai/speech-to-text"

# The product's three languages -> Sarvam's BCP-47 codes. Deliberately explicit
# (not a generic f"{lang}-IN") so an unsupported language fails loudly instead
# of guessing a code Sarvam might reject or silently mis-detect.
LANGUAGE_TO_SARVAM_CODE: dict[str, str] = {
    "mr": "mr-IN",
    "hi": "hi-IN",
    "en": "en-IN",
}


class SarvamASRProvider:
    name = "sarvam"

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "saaras:v3",
        base_url: str = SARVAM_STT_URL,
        client: httpx.Client | None = None,
        timeout_s: float = 60.0,
    ) -> None:
        if not api_key:
            raise ValueError("SarvamASRProvider requires a non-empty api_key")
        self._api_key = api_key
        self._model = model
        self._base_url = base_url
        self._client = client or httpx.Client(timeout=timeout_s)

    def transcribe(self, audio_path: Path, *, language: str) -> TranscriptionResult:
        language_code = LANGUAGE_TO_SARVAM_CODE.get(language)
        if language_code is None:
            raise ValueError(
                f"unsupported language {language!r}; expected one of "
                f"{sorted(LANGUAGE_TO_SARVAM_CODE)}"
            )

        started = time.perf_counter()
        with audio_path.open("rb") as audio_file:
            try:
                response = self._client.post(
                    self._base_url,
                    headers={"api-subscription-key": self._api_key},
                    data={"language_code": language_code, "model": self._model},
                    files={"file": (audio_path.name, audio_file, "audio/wav")},
                )
            except httpx.HTTPError as exc:
                raise ASRProviderError(f"Sarvam request failed: {exc}") from exc
        latency_ms = (time.perf_counter() - started) * 1000

        if response.status_code != httpx.codes.OK:
            # Never include response headers/body verbatim here — could echo
            # back request metadata; the status code is enough to diagnose.
            raise ASRProviderError(f"Sarvam returned HTTP {response.status_code}")

        body = response.json()
        return TranscriptionResult(
            transcript=body.get("transcript", ""),
            latency_ms=latency_ms,
            language_code=body.get("language_code"),
            request_id=body.get("request_id"),
        )

    def close(self) -> None:
        self._client.close()
