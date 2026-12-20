"""TTSProvider — the interface every text-to-speech backend implements.

CLAUDE.md: "Every external provider sits behind a Protocol/interface." Used by
content-service to pre-render the approved content cache at publish time, and
(later) by voice-runner for dynamically-filled utterances the cache can't cover.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class SynthesisResult:
    audio: bytes  # raw audio bytes, decoded from whatever the provider returns
    latency_ms: float
    request_id: str | None = None


class TTSProviderError(Exception):
    """A TTS request failed (network, HTTP error, bad response shape, ...)."""


class TTSProvider(Protocol):
    name: str

    def synthesize(self, text: str, *, language: str, voice: str) -> SynthesisResult:
        """Synthesize speech for ``text``. ``language`` is a short code from
        providers.asr.base.SUPPORTED_LANGUAGES. Raises TTSProviderError for a
        real but failed request.
        """
        ...  # pragma: no cover - Protocol stub body, never executed
