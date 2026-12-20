"""voice-runner's own config: SARVAM_API_KEY, plus the dev-only Twilio settings.

Database access reuses ``care_api.config.get_settings()`` directly (voice-runner
already depends on ``care-api`` in the workspace) instead of re-reading a DB
URL a second way — specifically ``database_url_system`` (role: ``care_system``,
BYPASSRLS), not ``database_url`` (``care_app``, care-api's own facility-scoped
request path) — see ``voice_runner/cli.py`` and ``care_api.config``'s
docstring for why voice-runner needs the cross-facility role.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py -> voice_runner/ -> src/ -> packages/voice-runner/ -> packages/ -> repo root
PACKAGE_DIR = Path(__file__).resolve().parent.parent.parent


def _find_dotenv(start: Path) -> Path | str:
    for directory in (start, *start.parents):
        candidate = directory / ".env"
        if candidate.is_file():
            return candidate
    return ".env"  # pragma: no cover - no .env anywhere above `start` (the normal case in CI)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_find_dotenv(PACKAGE_DIR),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    sarvam_api_key: str | None = Field(default=None)

    # Dev-only Twilio harness (voice_runner.twilio_call) — see
    # providers.carrier.twilio for why it never carries a real patient.
    twilio_account_sid: str | None = Field(default=None)
    twilio_auth_token: str | None = Field(default=None)
    twilio_from_number: str | None = Field(default=None)
    #: Comma-separated E.164 numbers the harness may dial. Empty dials nothing.
    twilio_allowed_to_numbers: str | None = Field(default=None)
    #: The https tunnel URL (ngrok) the carrier calls back on; ``--public-url``
    #: overrides it.
    public_webhook_base_url: str | None = Field(default=None)


def get_settings() -> Settings:
    return Settings()
