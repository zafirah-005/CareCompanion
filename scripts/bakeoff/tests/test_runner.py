"""Runner tests: real ffmpeg (so degradation genuinely runs), fake ASR
providers (so nothing hits the network)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from providers.asr.base import ASRProviderError, ASRProviderNotImplemented, TranscriptionResult

from bakeoff.audio import ffmpeg_available
from bakeoff.runner import BakeoffError, run_bakeoff

pytestmark = pytest.mark.skipif(not ffmpeg_available(), reason="ffmpeg not on PATH")


class FakeASRProvider:
    """Returns the reference text back (perfect WER) unless told otherwise."""

    def __init__(
        self, name: str = "fake", *, transcript: str | None = None, error: Exception | None = None
    ) -> None:
        self.name = name
        self._transcript = transcript
        self._error = error
        self.calls: list[tuple[Path, str]] = []

    def transcribe(self, audio_path: Path, *, language: str) -> TranscriptionResult:
        self.calls.append((audio_path, language))
        if self._error is not None:
            raise self._error
        transcript = self._transcript if self._transcript is not None else "placeholder"
        return TranscriptionResult(transcript=transcript, latency_ms=42.0)


def test_run_bakeoff_scores_perfect_wer_for_an_echo_provider(
    samples_dir: Path, tmp_path: Path
) -> None:
    # samples_dir's fixture reference texts are "नमस्कार" (mr) / "नमस्ते" (hi) —
    # echo them back per language so WER should come out to exactly 0.
    provider = FakeASRProvider()

    def echoing_transcribe(audio_path: Path, *, language: str) -> TranscriptionResult:
        provider.calls.append((audio_path, language))
        transcript = "नमस्कार" if language == "mr" else "नमस्ते"
        return TranscriptionResult(transcript=transcript, latency_ms=10.0)

    provider.transcribe = echoing_transcribe  # type: ignore[method-assign]

    results, warnings = run_bakeoff(
        samples_dir=samples_dir, output_dir=tmp_path / "out", providers=[provider]
    )

    assert warnings == []
    mr_clean = next(r for r in results if r.language == "mr" and r.degradation_level == "clean")
    assert mr_clean.wer == 0.0
    assert mr_clean.utterance_count == 1
    # 2 languages x 3 degradation levels = 6 calls
    assert len(provider.calls) == 6


def test_run_bakeoff_writes_a_latency_record_per_request(samples_dir: Path, tmp_path: Path) -> None:
    output_dir = tmp_path / "out"
    run_bakeoff(samples_dir=samples_dir, output_dir=output_dir, providers=[FakeASRProvider()])

    lines = (output_dir / "latency.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 6  # 2 languages x 3 levels
    record = json.loads(lines[0])
    assert record["ok"] is True
    assert record["latency_ms"] == 42.0
    assert "transcript" not in record


def test_run_bakeoff_records_a_stub_provider_and_stops_calling_it(
    samples_dir: Path, tmp_path: Path
) -> None:
    stub = FakeASRProvider("bhashini", error=ASRProviderNotImplemented("not wired up yet"))

    results, _ = run_bakeoff(samples_dir=samples_dir, output_dir=tmp_path / "out", providers=[stub])

    stub_result = next(r for r in results if r.provider == "bhashini")
    assert stub_result.note == "not wired up yet"
    assert stub_result.language == "-"
    # First call raises NotImplemented; the runner must not call it again.
    assert len(stub.calls) == 1


def test_run_bakeoff_records_a_failed_request_without_crashing(
    samples_dir: Path, tmp_path: Path
) -> None:
    flaky = FakeASRProvider("flaky", error=ASRProviderError("HTTP 500"))

    results, _ = run_bakeoff(
        samples_dir=samples_dir, output_dir=tmp_path / "out", providers=[flaky]
    )

    mr_clean = next(r for r in results if r.language == "mr" and r.degradation_level == "clean")
    assert mr_clean.utterance_count == 0
    assert mr_clean.note == "1 request(s) failed"


def test_run_bakeoff_records_a_degradation_failure_for_every_provider(
    samples_dir: Path, tmp_path: Path
) -> None:
    a, b = FakeASRProvider("a"), FakeASRProvider("b")

    results, _ = run_bakeoff(
        samples_dir=samples_dir,
        output_dir=tmp_path / "out",
        providers=[a, b],
        degradation_levels=("not_a_real_level",),
    )

    assert a.calls == []  # degrade() never produced a file to transcribe
    assert b.calls == []
    # 1 utterance per language per provider -> 1 recorded failure per group.
    for r in results:
        assert r.note == "1 request(s) failed"


def test_run_bakeoff_raises_on_an_empty_corpus(tmp_path: Path) -> None:
    with pytest.raises(BakeoffError, match="no utterances found"):
        run_bakeoff(
            samples_dir=tmp_path / "empty",
            output_dir=tmp_path / "out",
            providers=[FakeASRProvider()],
        )


def test_run_bakeoff_surfaces_discovery_warnings(samples_dir: Path, tmp_path: Path) -> None:
    (samples_dir / "mr" / "orphan.wav").write_bytes(b"x")

    _, warnings = run_bakeoff(
        samples_dir=samples_dir, output_dir=tmp_path / "out", providers=[FakeASRProvider()]
    )

    assert any("orphan.wav" in str(w.audio_path) for w in warnings)


def test_run_bakeoff_can_be_scoped_to_a_subset_of_languages(
    samples_dir: Path, tmp_path: Path
) -> None:
    # samples_dir fixture has both mr and hi.
    results, _ = run_bakeoff(
        samples_dir=samples_dir,
        output_dir=tmp_path / "out",
        providers=[FakeASRProvider()],
        languages=("mr",),
    )

    assert {r.language for r in results} == {"mr"}


def test_run_bakeoff_raises_when_the_language_filter_matches_nothing(
    samples_dir: Path, tmp_path: Path
) -> None:
    with pytest.raises(BakeoffError, match=r"\['en'\]"):
        run_bakeoff(
            samples_dir=samples_dir,
            output_dir=tmp_path / "out",
            providers=[FakeASRProvider()],
            languages=("en",),  # samples_dir fixture only has mr/hi
        )
