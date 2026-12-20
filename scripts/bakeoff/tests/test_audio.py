"""Real ffmpeg, synthetic audio — no network, no checked-in recordings."""

from __future__ import annotations

import wave
from pathlib import Path

import pytest

from bakeoff.audio import DEGRADATION_LEVELS, AudioDegradationError, degrade, ffmpeg_available

pytestmark = pytest.mark.skipif(not ffmpeg_available(), reason="ffmpeg not on PATH")


def test_ffmpeg_available_reflects_path() -> None:
    assert ffmpeg_available() is True


@pytest.mark.parametrize("level", DEGRADATION_LEVELS)
def test_degrade_produces_a_valid_mono_wav_at_the_right_rate(
    make_wav, tmp_path: Path, level: str
) -> None:
    source = make_wav()
    dest = degrade(source, level, tmp_path / "out")

    assert dest.exists()
    with wave.open(str(dest), "rb") as wav_file:
        assert wav_file.getnchannels() == 1
        assert wav_file.getsampwidth() == 2  # 16-bit PCM
        expected_rate = 16_000 if level == "clean" else 8_000
        assert wav_file.getframerate() == expected_rate
        assert wav_file.getnframes() > 0


def test_degrade_leaves_no_intermediate_codec_file_behind(make_wav, tmp_path: Path) -> None:
    source = make_wav()
    workdir = tmp_path / "out"
    degrade(source, "telephony_gsm", workdir)

    leftovers = [p for p in workdir.iterdir() if p.suffix == ".gsm"]
    assert leftovers == []


def test_degrade_rejects_an_unknown_level(make_wav, tmp_path: Path) -> None:
    with pytest.raises(AudioDegradationError, match="unknown degradation level"):
        degrade(make_wav(), "telephony_5g", tmp_path / "out")


def test_degrade_wraps_ffmpeg_failure(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist.wav"
    with pytest.raises(AudioDegradationError, match="ffmpeg exited"):
        degrade(missing, "clean", tmp_path / "out")
