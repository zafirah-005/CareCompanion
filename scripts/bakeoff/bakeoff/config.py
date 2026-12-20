"""Credentials and paths. Reads from the repo-root ``.env`` — never hardcode a
key, never print one.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# scripts/bakeoff/bakeoff/config.py -> scripts/bakeoff/ -> scripts/ -> repo root
PROJECT_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = PROJECT_DIR.parent.parent

DEFAULT_SAMPLES_DIR = PROJECT_DIR / "samples"
DEFAULT_OUTPUT_DIR = PROJECT_DIR / "output"
DEFAULT_REPORT_PATH = REPO_ROOT / "docs" / "bakeoff-results.md"


def _find_dotenv(start: Path) -> Path | None:
    for directory in (start, *start.parents):
        candidate = directory / ".env"
        if candidate.is_file():
            return candidate
    return None  # pragma: no cover - no .env anywhere above `start`


@dataclass(frozen=True)
class Credentials:
    sarvam_api_key: str | None
    bhashini_user_id: str | None
    bhashini_api_key: str | None


def load_credentials() -> Credentials:
    """Load ``.env`` (repo root, found by walking up from this file) into the
    environment — real env vars already set still win — then read the keys."""
    dotenv_path = _find_dotenv(PROJECT_DIR)
    if dotenv_path is not None:
        load_dotenv(dotenv_path, override=False)
    return Credentials(
        sarvam_api_key=os.environ.get("SARVAM_API_KEY") or None,
        bhashini_user_id=os.environ.get("BHASHINI_USER_ID") or None,
        bhashini_api_key=os.environ.get("BHASHINI_API_KEY") or None,
    )
