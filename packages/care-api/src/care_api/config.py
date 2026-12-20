"""Runtime configuration for care-api.

Three database URLs by design (see ``db/schema.sql`` and ``packages/care-api/README.md``):

* ``database_url`` — the FastAPI application connection. It authenticates as
  ``care_app``, a role that has only ``SELECT, INSERT`` on ``audit_log`` and is
  subject to row-level security (DB-05, migration 0005) — every session must
  set ``app.current_facility_id`` (``api/deps.py::get_actor_context``) or it
  sees no patient-scoped rows at all.
* ``database_url_migrations`` — Alembic's connection. It authenticates as the table
  owner so it can run ``GRANT`` / ``REVOKE`` / ``CREATE ROLE``. The app never uses it.
* ``database_url_system`` — for processes that legitimately operate across every
  facility at once and have no single "acting user" to scope a session to:
  ``scheduler`` (sweeps all active patients to evaluate rules) and
  ``voice-runner`` (calls whichever patient it's currently placing a call for,
  possibly in a different facility per call). Authenticates as ``care_system``,
  a role with the same grants as ``care_app`` but ``BYPASSRLS`` — it is NOT for
  care-api itself, which must stay facility-scoped.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _find_dotenv() -> Path | str:
    """Nearest ``.env`` walking up from the CWD, so ``make`` works from any dir.

    Real environment variables still take precedence (that is how CI supplies the
    two URLs); this only helps local runs.
    """
    for directory in (Path.cwd(), *Path.cwd().parents):
        candidate = directory / ".env"
        if candidate.is_file():
            return candidate
    return ".env"  # pragma: no cover - no .env anywhere (the normal case in CI)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_find_dotenv(),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    database_url: str = Field(
        default="postgresql+psycopg://care_app:care_app@localhost:5432/care_companion",
        description="Application DB connection (role: care_app).",
    )
    database_url_migrations: str | None = Field(
        default=None,
        description="Owner DB connection for Alembic. Falls back to database_url.",
    )
    database_url_system: str = Field(
        default="postgresql+psycopg://care_system:care_system@localhost:5432/care_companion",
        description=(
            "Cross-facility DB connection for scheduler/voice-runner (role: "
            "care_system, BYPASSRLS). Not used by care-api's own request path."
        ),
    )
    redis_url: str = Field(default="redis://localhost:6379/0")
    voice_runner_url: str = Field(
        default="http://127.0.0.1:8766",
        description=(
            "Where care-api asks voice-runner to place a call: its loopback-only control "
            "port, never the tunnelled public one. Dev-only calling."
        ),
    )
    twilio_allowed_to_numbers: str = Field(
        default="",
        description=(
            "Dev-only: comma-separated E.164 numbers the Twilio dev dialer may ring. "
            "care-api reads it only so ``python -m care_api.dev_seed`` can create a demo "
            "patient on one of them; the dialer itself lives in voice-runner."
        ),
    )
    #: development | staging | production, ... — content_service's dev-only
    #: ALLOW_DRAFT_CONTENT gate reads this to fail loudly if ever set true
    #: outside development.
    environment: str = Field(default="development")

    @property
    def alembic_url(self) -> str:
        """The connection Alembic should use: the owner URL when set, else the app URL."""
        return self.database_url_migrations or self.database_url


@lru_cache
def get_settings() -> Settings:
    """Process-wide settings singleton."""
    return Settings()
