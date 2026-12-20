"""Where pre-rendered TTS audio actually lives.

No real object storage exists in this project yet (``docs/status.md``:
``RECORDINGS_BUCKET`` is still blank, no Terraform exists anywhere in the
repo) — ``LocalAudioStore`` is the honest choice for now: a plain local
directory, behind a ``Protocol`` so a real S3-backed implementation is a
drop-in swap once that infra decision is made, per CLAUDE.md's "every external
provider sits behind an interface."
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol


class AudioStore(Protocol):
    def save(self, content: bytes, *, key: str) -> str:
        """Persist ``content`` under ``key``; return a URI it can be read back from."""
        ...  # pragma: no cover - Protocol stub body, never executed


class LocalAudioStore:
    def __init__(self, directory: Path) -> None:
        self._directory = directory
        self._directory.mkdir(parents=True, exist_ok=True)

    def save(self, content: bytes, *, key: str) -> str:
        path = self._directory / key.replace("/", "_")
        path.write_bytes(content)
        return path.resolve().as_uri()
