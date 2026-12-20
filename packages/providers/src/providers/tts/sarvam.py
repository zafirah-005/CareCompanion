"""Sarvam text-to-speech — POST https://api.sarvam.ai/text-to-speech.

Contract (docs.sarvam.ai, checked 2026-09-02): JSON body with ``text``,
``language_code`` in BCP-47 (``mr-IN`` / ``hi-IN`` / ``en-IN``), ``speaker``
(voice) and ``model``; auth via the ``api-subscription-key`` header (never a
bearer token, matching ``providers.asr.sarvam``). The response is **not** raw
audio — it's JSON with ``audios``, a list of base64-encoded WAV strings (one
per input text; this provider always sends one text and decodes ``audios[0]``).

The model is pinned explicitly (``bulbul:v3``) rather than left to Sarvam's own
default, for the same reason as the STT provider: reproducibility, and because
voice-runner already found Sarvam's own default (``bulbul:v2``) deprecated
server-side (see packages/voice-runner/src/voice_runner/pipeline.py).
"""

from __future__ import annotations

import base64
import time

import httpx

from providers.asr.sarvam import LANGUAGE_TO_SARVAM_CODE
from providers.tts.base import SynthesisResult, TTSProviderError

SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"


class SarvamTTSProvider:
    name = "sarvam"

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "bulbul:v3",
        base_url: str = SARVAM_TTS_URL,
        client: httpx.Client | None = None,
        timeout_s: float = 60.0,
    ) -> None:
        if not api_key:
            raise ValueError("SarvamTTSProvider requires a non-empty api_key")
        self._api_key = api_key
        self._model = model
        self._base_url = base_url
        self._client = client or httpx.Client(timeout=timeout_s)

    def synthesize(self, text: str, *, language: str, voice: str) -> SynthesisResult:
        language_code = LANGUAGE_TO_SARVAM_CODE.get(language)
        if language_code is None:
            raise ValueError(
                f"unsupported language {language!r}; expected one of "
                f"{sorted(LANGUAGE_TO_SARVAM_CODE)}"
            )

        started = time.perf_counter()
        try:
            response = self._client.post(
                self._base_url,
                headers={"api-subscription-key": self._api_key},
                json={
                    "text": text,
                    "language_code": language_code,
                    "speaker": voice,
                    "model": self._model,
                },
            )
        except httpx.HTTPError as exc:
            raise TTSProviderError(f"Sarvam request failed: {exc}") from exc
        latency_ms = (time.perf_counter() - started) * 1000

        if response.status_code != httpx.codes.OK:
            # Never include response headers/body verbatim here — could echo
            # back request metadata; the status code is enough to diagnose.
            raise TTSProviderError(f"Sarvam returned HTTP {response.status_code}")

        body = response.json()
        audios = body.get("audios") or []
        if not audios:
            raise TTSProviderError("Sarvam response contained no audio")

        return SynthesisResult(
            audio=base64.b64decode(audios[0]),
            latency_ms=latency_ms,
            request_id=body.get("request_id"),
        )

    def close(self) -> None:
        self._client.close()
