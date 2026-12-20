"""content-service's own config: just ALLOW_DRAFT_CONTENT.

Database access and ``environment`` reuse ``care_api.config.get_settings()``
directly (content-service already depends on ``care-api`` in the workspace).
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from care_api.config import get_settings as get_care_api_settings

# config.py -> content_service/ -> src/ -> packages/content-service/ -> packages/ -> repo root
PACKAGE_DIR = Path(__file__).resolve().parent.parent.parent


def _find_dotenv(start: Path) -> Path | str:
    for directory in (start, *start.parents):
        candidate = directory / ".env"
        if candidate.is_file():
            return candidate
    return ".env"  # pragma: no cover - no .env anywhere above `start` (the normal case in CI)


class DraftContentNotAllowedError(Exception):
    """``ALLOW_DRAFT_CONTENT=true`` was set outside development. Refused
    immediately — at settings-construction time, not only when a draft item is
    first requested — so a misconfigured deployment fails at startup, loudly."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_find_dotenv(PACKAGE_DIR),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    allow_draft_content: bool = Field(default=False)


def check_draft_content_flag(*, allow_draft_content: bool, environment: str) -> None:
    """The loud half of the requirement: this combination must never be
    silently tolerated. Called eagerly by ``get_settings()`` below (fail at
    process start) and again by ``content_service.resolution.
    resolve_for_speech`` (defense in depth, and what the required "draft
    content can't reach production" test exercises directly)."""
    if allow_draft_content and environment != "development":
        raise DraftContentNotAllowedError(
            f"ALLOW_DRAFT_CONTENT=true is not permitted outside development "
            f"(environment={environment!r}). This must never be set in staging or production."
        )


def get_settings() -> Settings:
    settings = Settings()
    check_draft_content_flag(
        allow_draft_content=settings.allow_draft_content,
        environment=get_care_api_settings().environment,
    )
    return settings
