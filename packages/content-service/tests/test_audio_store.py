from __future__ import annotations

from pathlib import Path

from content_service.audio_store import LocalAudioStore


def test_save_writes_the_bytes_and_returns_a_file_uri(tmp_path: Path) -> None:
    store = LocalAudioStore(tmp_path / "cache")

    uri = store.save(b"fake audio bytes", key="abc-123/anushka")

    assert uri.startswith("file:")
    assert (tmp_path / "cache" / "abc-123_anushka").read_bytes() == b"fake audio bytes"


def test_save_creates_the_directory_if_missing(tmp_path: Path) -> None:
    target_dir = tmp_path / "does" / "not" / "exist" / "yet"

    LocalAudioStore(target_dir)

    assert target_dir.is_dir()


def test_save_sanitises_slashes_in_the_key(tmp_path: Path) -> None:
    store = LocalAudioStore(tmp_path)

    store.save(b"x", key="a/b/c")

    assert (tmp_path / "a_b_c").exists()
