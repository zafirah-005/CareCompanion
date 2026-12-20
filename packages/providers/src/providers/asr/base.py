"""ASRProvider — the interface every speech-to-text backend implements.

CLAUDE.md: "Every external provider sits behind a Protocol/interface. The ASR
provider in particular is likely to change." Used by the offline bake-off
harness (batch: transcribe a file) and by voice-runner's
``SarvamSegmentedSTTService`` (wraps the same batch call per VAD-detected
utterance) — one interface, two callers, no duplication.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

# The product's three languages (CLAUDE.md) — a short code, as used for the
# bake-off's samples/<language>/ directory layout and voice-runner's
# preferred_language handling alike.
SUPPORTED_LANGUAGES = ("mr", "hi", "en")


@dataclass(frozen=True)
class TranscriptionResult:
    transcript: str
    latency_ms: float
    language_code: str | None = None  # provider's own code, e.g. "mr-IN"
    request_id: str | None = None


class ASRProviderError(Exception):
    """An ASR request failed (network, HTTP error, bad response shape, ...)."""


class ASRProviderNotImplemented(ASRProviderError):
    """This provider is a stub — the caller records it as skipped, not a failure."""


class ASRProvider(Protocol):
    name: str

    def transcribe(self, audio_path: Path, *, language: str) -> TranscriptionResult:
        """Transcribe one audio file. ``language`` is a short code from
        SUPPORTED_LANGUAGES. Raises ASRProviderNotImplemented for a stub
        provider, ASRProviderError for a real but failed request.
        """
        ...  # pragma: no cover - Protocol stub body, never executed
