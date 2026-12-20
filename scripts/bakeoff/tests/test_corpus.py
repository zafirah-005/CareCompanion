from __future__ import annotations

from pathlib import Path

from bakeoff.corpus import discover


def test_discover_pairs_audio_with_its_reference_transcript(samples_dir: Path) -> None:
    utterances, warnings = discover(samples_dir)

    assert warnings == []
    assert {u.language for u in utterances} == {"mr", "hi"}
    by_language = {u.language: u for u in utterances}
    assert by_language["mr"].reference_text == "नमस्कार"
    assert by_language["mr"].audio_path.name == "greeting.wav"


def test_discover_warns_on_a_missing_transcript(samples_dir: Path) -> None:
    (samples_dir / "en").mkdir()
    (samples_dir / "en" / "orphan.wav").write_bytes(b"not real audio, just needs to exist")

    utterances, warnings = discover(samples_dir)

    assert not any(u.audio_path.name == "orphan.wav" for u in utterances)
    assert any("orphan.wav" in str(w.audio_path) and "no matching" in w.reason for w in warnings)


def test_discover_warns_on_an_empty_transcript(samples_dir: Path) -> None:
    (samples_dir / "mr" / "empty.wav").write_bytes(b"placeholder")
    (samples_dir / "mr" / "empty.txt").write_text("   ", encoding="utf-8")

    utterances, warnings = discover(samples_dir)

    assert not any(u.audio_path.name == "empty.wav" for u in utterances)
    assert any("empty" in w.reason for w in warnings)


def test_discover_ignores_non_language_directories_and_files(samples_dir: Path) -> None:
    (samples_dir / "README.md").write_text("not a language dir", encoding="utf-8")
    (samples_dir / "xx").mkdir()  # not one of mr/hi/en
    (samples_dir / "xx" / "clip.wav").write_bytes(b"x")
    (samples_dir / "xx" / "clip.txt").write_text("hello", encoding="utf-8")

    utterances, warnings = discover(samples_dir)

    assert {u.language for u in utterances} == {"mr", "hi"}
    assert warnings == []


def test_discover_on_a_missing_directory_returns_nothing(tmp_path: Path) -> None:
    utterances, warnings = discover(tmp_path / "does-not-exist")
    assert utterances == []
    assert warnings == []
