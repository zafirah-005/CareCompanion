"""Discover a folder of audio files plus a reference transcript for each.

Layout: ``samples/<language>/<name>.<audio-ext>`` with a sibling
``<name>.txt`` holding the ground-truth transcript (UTF-8). ``<language>`` is
one of the short codes in ``asr.SUPPORTED_LANGUAGES``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from providers.asr.base import SUPPORTED_LANGUAGES

AUDIO_EXTENSIONS: frozenset[str] = frozenset({".wav", ".mp3", ".m4a", ".flac", ".ogg"})


@dataclass(frozen=True)
class Utterance:
    language: str
    audio_path: Path
    reference_text: str


@dataclass(frozen=True)
class DiscoveryWarning:
    audio_path: Path
    reason: str


def discover(samples_dir: Path) -> tuple[list[Utterance], list[DiscoveryWarning]]:
    """Every (audio, transcript) pair found. Files without a matching
    transcript are reported as warnings, not errors — a corpus is usually
    built up incrementally."""
    utterances: list[Utterance] = []
    warnings: list[DiscoveryWarning] = []

    if not samples_dir.is_dir():
        return utterances, warnings

    for language_dir in sorted(p for p in samples_dir.iterdir() if p.is_dir()):
        language = language_dir.name
        if language not in SUPPORTED_LANGUAGES:
            continue  # not one of mr/hi/en — e.g. a README or .gitkeep sits beside these
        for audio_path in sorted(language_dir.iterdir()):
            if audio_path.suffix.lower() not in AUDIO_EXTENSIONS:
                continue
            transcript_path = audio_path.with_suffix(".txt")
            if not transcript_path.is_file():
                warnings.append(
                    DiscoveryWarning(audio_path, "no matching .txt reference transcript")
                )
                continue
            reference_text = transcript_path.read_text(encoding="utf-8").strip()
            if not reference_text:
                warnings.append(DiscoveryWarning(audio_path, "reference transcript is empty"))
                continue
            utterances.append(
                Utterance(language=language, audio_path=audio_path, reference_text=reference_text)
            )

    return utterances, warnings
