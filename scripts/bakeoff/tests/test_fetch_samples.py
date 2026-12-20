"""fetch_samples tests — load_dataset is monkeypatched throughout. No network,
no real HuggingFace access, ever."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import soundfile as sf

from bakeoff import fetch_samples as fs


class _FakeStreamedDataset:
    """Stands in for the IterableDataset load_dataset(..., streaming=True) returns."""

    def __init__(self, examples: list[dict[str, Any]]) -> None:
        self._examples = examples

    def cast_column(self, name: str, feature: object) -> _FakeStreamedDataset:
        del name, feature
        return self

    def __iter__(self):
        return iter(self._examples)


def _wav_bytes(num_samples: int, sampling_rate: int = 16_000) -> bytes:
    buffer = io.BytesIO()
    sf.write(buffer, np.zeros(num_samples, dtype=np.float32), sampling_rate, format="WAV")
    return buffer.getvalue()


def _fleurs_example(idx: int, *, num_samples: int, text: str = "नमस्कार") -> dict[str, Any]:
    # Audio(decode=False): the real dataset hands back {"bytes", "path"}, not a
    # pre-decoded array — mirror that shape here.
    return {
        "id": idx,
        "num_samples": num_samples,
        "audio": {"bytes": _wav_bytes(num_samples), "path": None},
        "raw_transcription": text,
    }


def test_fetch_samples_writes_wav_and_txt_pairs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    examples = [_fleurs_example(0, num_samples=16_000 * 3, text="नमस्कार")]
    monkeypatch.setattr(fs, "load_dataset", lambda *a, **k: _FakeStreamedDataset(examples))

    summary = fs.fetch_samples(
        fs.DATASETS["fleurs"], count=5, max_duration_s=10.0, out_dir=tmp_path
    )

    assert summary.written == 1
    assert (tmp_path / "fleurs_000.wav").exists()
    assert (tmp_path / "fleurs_000.txt").read_text(encoding="utf-8") == "नमस्कार"


def test_fetch_samples_skips_clips_over_the_duration_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    examples = [
        _fleurs_example(0, num_samples=16_000 * 15),  # 15s -> too long
        _fleurs_example(1, num_samples=16_000 * 4),  # 4s -> kept
    ]
    monkeypatch.setattr(fs, "load_dataset", lambda *a, **k: _FakeStreamedDataset(examples))

    summary = fs.fetch_samples(
        fs.DATASETS["fleurs"], count=5, max_duration_s=10.0, out_dir=tmp_path
    )

    assert summary.written == 1
    assert summary.skipped_too_long == 1
    assert (tmp_path / "fleurs_000.wav").exists()  # first written index is always 0


def test_fetch_samples_skips_empty_transcripts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    examples = [
        _fleurs_example(0, num_samples=16_000 * 2, text="   "),
        _fleurs_example(1, num_samples=16_000 * 2, text="नमस्कार"),
    ]
    monkeypatch.setattr(fs, "load_dataset", lambda *a, **k: _FakeStreamedDataset(examples))

    summary = fs.fetch_samples(
        fs.DATASETS["fleurs"], count=5, max_duration_s=10.0, out_dir=tmp_path
    )

    assert summary.written == 1
    assert summary.skipped_empty_text == 1


def test_fetch_samples_stops_at_count_even_with_more_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    examples = [_fleurs_example(i, num_samples=16_000 * 2) for i in range(10)]
    monkeypatch.setattr(fs, "load_dataset", lambda *a, **k: _FakeStreamedDataset(examples))

    summary = fs.fetch_samples(
        fs.DATASETS["fleurs"], count=3, max_duration_s=10.0, out_dir=tmp_path
    )

    assert summary.written == 3
    assert summary.scanned == 3  # stopped scanning once count was reached
    assert sorted(p.name for p in tmp_path.glob("*.wav")) == [
        "fleurs_000.wav",
        "fleurs_001.wav",
        "fleurs_002.wav",
    ]


def test_fetch_samples_gives_up_after_the_scan_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Every example is too long -> never written, but scanning must still stop.
    examples = [_fleurs_example(i, num_samples=16_000 * 99) for i in range(1000)]
    monkeypatch.setattr(fs, "load_dataset", lambda *a, **k: _FakeStreamedDataset(examples))

    summary = fs.fetch_samples(
        fs.DATASETS["fleurs"], count=5, max_duration_s=10.0, out_dir=tmp_path, max_scan=50
    )

    assert summary.written == 0
    assert summary.scanned == 50


def test_fetch_samples_wraps_a_streaming_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _raise(*a: object, **k: object) -> None:
        raise RuntimeError("401 Unauthorized")

    monkeypatch.setattr(fs, "load_dataset", _raise)

    with pytest.raises(fs.FetchError, match="could not stream"):
        fs.fetch_samples(fs.DATASETS["fleurs"], count=5, max_duration_s=10.0, out_dir=tmp_path)


def test_fetch_samples_error_hints_at_gated_dataset_auth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _raise(*a: object, **k: object) -> None:
        raise RuntimeError("401 Unauthorized")

    monkeypatch.setattr(fs, "load_dataset", _raise)

    with pytest.raises(fs.FetchError, match="huggingface-cli login"):
        fs.fetch_samples(fs.DATASETS["indicvoices"], count=5, max_duration_s=10.0, out_dir=tmp_path)


def test_indicvoices_duration_reads_the_duration_field() -> None:
    spec = fs.DATASETS["indicvoices"]
    assert spec.duration_seconds({"duration": 4.5}) == 4.5
    assert spec.duration_seconds({}) is None


def test_build_arg_parser_defaults() -> None:
    args = fs._build_arg_parser().parse_args([])
    assert args.dataset == "fleurs"
    assert args.count == fs.DEFAULT_COUNT
    assert args.out_dir.name == "mr"


def test_main_reports_a_fetch_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def _raise(*a: object, **k: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(fs, "load_dataset", _raise)

    exit_code = fs.main(["--out-dir", str(tmp_path), "--count", "1"])

    assert exit_code == 1


def test_main_warns_when_fewer_than_requested_are_found(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    examples = [_fleurs_example(0, num_samples=16_000 * 2)]
    monkeypatch.setattr(fs, "load_dataset", lambda *a, **k: _FakeStreamedDataset(examples))

    exit_code = fs.main(["--out-dir", str(tmp_path), "--count", "5"])

    assert exit_code == 0
    assert "only found 1/5" in capsys.readouterr().err


def test_main_writes_the_requested_count(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    examples = [_fleurs_example(i, num_samples=16_000 * 2) for i in range(3)]
    monkeypatch.setattr(fs, "load_dataset", lambda *a, **k: _FakeStreamedDataset(examples))

    exit_code = fs.main(["--out-dir", str(tmp_path), "--count", "3"])

    assert exit_code == 0
    assert "wrote 3 clip(s)" in capsys.readouterr().out


def test_read_audio_falls_back_to_a_path_when_there_are_no_embedded_bytes(tmp_path: Path) -> None:
    wav_path = tmp_path / "clip.wav"
    sf.write(wav_path, np.zeros(1_600, dtype=np.float32), 16_000)

    array, sampling_rate = fs._read_audio({"bytes": None, "path": str(wav_path)})

    assert sampling_rate == 16_000
    assert len(array) == 1_600


def test_read_audio_raises_when_neither_bytes_nor_path_is_present() -> None:
    with pytest.raises(fs.FetchError, match="neither embedded bytes"):
        fs._read_audio({"bytes": None, "path": None})
