"""Per-request latency log — one JSON line per transcription attempt.

Numbers only: provider, language, degradation level, file name, latency,
success/error. Never the transcript or reference text — this file is meant to
be readable (and shareable) without carrying any speech content.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class LatencyRecord:
    provider: str
    language: str
    degradation_level: str
    audio_file: str
    latency_ms: float | None
    ok: bool
    error: str | None = None


def write_jsonl(records: Iterable[LatencyRecord], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for record in records:
            fh.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile — no numpy dependency for one small calc."""
    if not values:
        raise ValueError("percentile() needs at least one value")
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, round(pct / 100 * (len(ordered) - 1))))
    return ordered[rank]
