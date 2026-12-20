from __future__ import annotations

from datetime import UTC, datetime

from bakeoff.report import GroupResult, render_markdown


def test_render_markdown_formats_wer_as_a_percentage_and_latency_as_ms() -> None:
    results = [
        GroupResult(
            provider="sarvam",
            language="mr",
            degradation_level="clean",
            utterance_count=10,
            wer=0.123,
            mean_latency_ms=456.7,
            p95_latency_ms=890.1,
        )
    ]
    markdown = render_markdown(results, generated_at=datetime(2026, 8, 31, tzinfo=UTC))

    assert "| sarvam | mr | clean | 10 | 12.3% | 457 | 890 |  |" in markdown


def test_render_markdown_renders_missing_numbers_as_an_em_dash() -> None:
    results = [
        GroupResult(provider="sarvam", language="mr", degradation_level="clean", utterance_count=0)
    ]
    markdown = render_markdown(results, generated_at=datetime(2026, 8, 31, tzinfo=UTC))

    assert "| — | — | — |" in markdown


def test_render_markdown_shows_a_stub_providers_note() -> None:
    results = [
        GroupResult(
            provider="bhashini",
            language="-",
            degradation_level="-",
            utterance_count=0,
            note="Bhashini is a stub",
        )
    ]
    markdown = render_markdown(results, generated_at=datetime(2026, 8, 31, tzinfo=UTC))

    assert "Bhashini is a stub" in markdown


def test_render_markdown_never_contains_a_raw_transcript_field() -> None:
    # GroupResult structurally cannot carry transcript text - nothing to leak.
    assert "transcript" not in GroupResult.__dataclass_fields__
    assert "reference" not in GroupResult.__dataclass_fields__
