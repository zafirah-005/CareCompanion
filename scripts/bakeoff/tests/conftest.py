"""Test fixtures. No network calls anywhere in this suite — Sarvam is exercised
against a mocked HTTP transport, never the real API.
"""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

import pytest


def _write_tone_wav(path: Path, *, seconds: float = 0.5, sample_rate: int = 22_050) -> None:
    """A tiny synthetic sine-tone WAV — enough for ffmpeg to actually resample
    and re-encode, without needing a real recording checked into the repo."""
    frame_count = int(seconds * sample_rate)
    with wave.open(str(path), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        frames = bytearray()
        for i in range(frame_count):
            sample = int(3000 * math.sin(2 * math.pi * 440 * i / sample_rate))
            frames += struct.pack("<h", sample)
        wav_file.writeframes(bytes(frames))


@pytest.fixture
def make_wav(tmp_path: Path):
    def _make(name: str = "sample.wav") -> Path:
        path = tmp_path / name
        _write_tone_wav(path)
        return path

    return _make


@pytest.fixture
def samples_dir(tmp_path: Path, make_wav) -> Path:
    """A minimal two-language corpus: samples/{mr,hi}/greeting.{wav,txt}."""
    root = tmp_path / "samples"
    for language, text in (("mr", "नमस्कार"), ("hi", "नमस्ते")):
        lang_dir = root / language
        lang_dir.mkdir(parents=True)
        _write_tone_wav(lang_dir / "greeting.wav")
        (lang_dir / "greeting.txt").write_text(text, encoding="utf-8")
    return root
