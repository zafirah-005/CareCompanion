"""Render the comparison table written to docs/bakeoff-results.md.

Aggregate numbers only (WER, latency stats, utterance counts) — never a
transcript or reference string. This file is git-tracked.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class GroupResult:
    provider: str
    language: str
    degradation_level: str
    utterance_count: int
    wer: float | None = None
    mean_latency_ms: float | None = None
    p95_latency_ms: float | None = None
    note: str | None = None


def _fmt_pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.1f}%"


def _fmt_ms(value: float | None) -> str:
    return "—" if value is None else f"{value:.0f}"


def render_markdown(results: list[GroupResult], *, generated_at: datetime) -> str:
    lines = [
        "# ASR bake-off results",
        "",
        f"Generated {generated_at.isoformat(timespec='seconds')} by `scripts/bakeoff`. "
        "WER is corpus-level (total edits / total reference words), not an "
        "average of per-utterance WER. Regenerate with `uv run bakeoff run`.",
        "",
        "| Provider | Language | Degradation | Utterances | WER "
        "| Mean latency (ms) | p95 latency (ms) | Notes |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in sorted(results, key=lambda r: (r.provider, r.language, r.degradation_level)):
        lines.append(
            f"| {r.provider} | {r.language} | {r.degradation_level} | {r.utterance_count} "
            f"| {_fmt_pct(r.wer)} | {_fmt_ms(r.mean_latency_ms)} | {_fmt_ms(r.p95_latency_ms)} "
            f"| {r.note or ''} |"
        )
    lines.append("")
    return "\n".join(lines)
