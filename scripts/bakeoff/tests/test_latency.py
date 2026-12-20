from __future__ import annotations

import json
from pathlib import Path

import pytest

from bakeoff.latency import LatencyRecord, percentile, write_jsonl


def test_write_jsonl_round_trips_records(tmp_path: Path) -> None:
    records = [
        LatencyRecord("sarvam", "mr", "clean", "a.wav", 120.5, True),
        LatencyRecord("sarvam", "mr", "telephony_gsm", "a.wav", None, False, "HTTP 500"),
    ]
    out = tmp_path / "latency.jsonl"

    write_jsonl(records, out)

    lines = out.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert first == {
        "provider": "sarvam",
        "language": "mr",
        "degradation_level": "clean",
        "audio_file": "a.wav",
        "latency_ms": 120.5,
        "ok": True,
        "error": None,
    }
    assert json.loads(lines[1])["error"] == "HTTP 500"


def test_write_jsonl_never_contains_transcript_text(tmp_path: Path) -> None:
    # Regression guard: LatencyRecord has no field for transcript/reference
    # text at all, so there's nothing to accidentally serialise.
    assert "transcript" not in LatencyRecord.__dataclass_fields__
    assert "reference" not in LatencyRecord.__dataclass_fields__


def test_percentile_nearest_rank() -> None:
    values = [10.0, 20.0, 30.0, 40.0, 50.0]
    assert percentile(values, 0) == 10.0
    assert percentile(values, 100) == 50.0
    assert percentile(values, 50) == 30.0


def test_percentile_requires_at_least_one_value() -> None:
    with pytest.raises(ValueError, match="at least one value"):
        percentile([], 95)
