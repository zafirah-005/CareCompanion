"""Degrade audio to telephony quality with ffmpeg.

Every degradation level ends in a plain 16-bit PCM mono WAV — the most widely
accepted shape for any ASR API — but the two telephony levels get there by an
encode/decode round-trip through the lossy codec, so the quantisation and
band-limiting artifacts of a real phone line are actually baked into the
samples, not just the sample rate.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

#: In quality order: unmodified baseline, then the two telephony codecs.
DEGRADATION_LEVELS: tuple[str, ...] = ("clean", "telephony_mulaw", "telephony_gsm")

_CLEAN_SAMPLE_RATE = 16_000  # Sarvam: "works best at audio sampled at 16kHz"
_TELEPHONY_SAMPLE_RATE = 8_000  # what a phone line actually carries


class AudioDegradationError(Exception):
    """ffmpeg failed, or an unknown degradation level was requested."""


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def _run_ffmpeg(args: list[str]) -> None:
    result = subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise AudioDegradationError(
            f"ffmpeg exited {result.returncode} for args {args}: {result.stderr.strip()}"
        )


def degrade(source: Path, level: str, workdir: Path) -> Path:
    """Produce ``workdir/<source.stem>.<level>.wav`` and return its path."""
    if level not in DEGRADATION_LEVELS:
        raise AudioDegradationError(
            f"unknown degradation level {level!r}; expected one of {DEGRADATION_LEVELS}"
        )

    workdir.mkdir(parents=True, exist_ok=True)
    dest = workdir / f"{source.stem}.{level}.wav"

    if level == "clean":
        _run_ffmpeg(
            [
                "-i",
                str(source),
                "-ar",
                str(_CLEAN_SAMPLE_RATE),
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                str(dest),
            ]
        )
        return dest

    if level == "telephony_mulaw":
        encoded = workdir / f"{source.stem}.mulaw.tmp.wav"
        _run_ffmpeg(
            [
                "-i",
                str(source),
                "-ar",
                str(_TELEPHONY_SAMPLE_RATE),
                "-ac",
                "1",
                "-c:a",
                "pcm_mulaw",
                str(encoded),
            ]
        )
    else:  # telephony_gsm
        encoded = workdir / f"{source.stem}.gsm.tmp.gsm"
        _run_ffmpeg(
            [
                "-i",
                str(source),
                "-ar",
                str(_TELEPHONY_SAMPLE_RATE),
                "-ac",
                "1",
                "-c:a",
                "libgsm",
                str(encoded),
            ]
        )

    # Decode back to linear PCM — what an ASR API actually receives after a
    # carrier hands the call off, not the raw codec bitstream.
    _run_ffmpeg(
        [
            "-i",
            str(encoded),
            "-ar",
            str(_TELEPHONY_SAMPLE_RATE),
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(dest),
        ]
    )
    encoded.unlink(missing_ok=True)
    return dest
