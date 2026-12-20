from __future__ import annotations

from types import SimpleNamespace

import pytest

import content_service.config as config_module
from content_service.config import (
    DraftContentNotAllowedError,
    Settings,
    check_draft_content_flag,
    get_settings,
)


def test_check_draft_content_flag_allows_draft_content_in_development() -> None:
    check_draft_content_flag(allow_draft_content=True, environment="development")


def test_check_draft_content_flag_allows_flag_off_anywhere() -> None:
    check_draft_content_flag(allow_draft_content=False, environment="production")


def test_check_draft_content_flag_refuses_draft_content_outside_development() -> None:
    with pytest.raises(DraftContentNotAllowedError, match="not permitted outside development"):
        check_draft_content_flag(allow_draft_content=True, environment="production")


def test_check_draft_content_flag_refuses_in_staging_too() -> None:
    with pytest.raises(DraftContentNotAllowedError):
        check_draft_content_flag(allow_draft_content=True, environment="staging")


def test_settings_reads_allow_draft_content_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOW_DRAFT_CONTENT", "true")
    assert Settings(_env_file=None).allow_draft_content is True


def test_settings_defaults_to_false(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ALLOW_DRAFT_CONTENT", raising=False)
    assert Settings(_env_file=None).allow_draft_content is False


def test_get_settings_succeeds_when_the_combo_is_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        config_module, "Settings", lambda: SimpleNamespace(allow_draft_content=False)
    )
    monkeypatch.setattr(
        config_module, "get_care_api_settings", lambda: SimpleNamespace(environment="production")
    )

    settings = get_settings()

    assert settings.allow_draft_content is False


def test_get_settings_fails_loudly_for_the_dangerous_combo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        config_module, "Settings", lambda: SimpleNamespace(allow_draft_content=True)
    )
    monkeypatch.setattr(
        config_module, "get_care_api_settings", lambda: SimpleNamespace(environment="production")
    )

    with pytest.raises(DraftContentNotAllowedError):
        get_settings()


def test_get_settings_allows_draft_content_true_in_real_development(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        config_module, "Settings", lambda: SimpleNamespace(allow_draft_content=True)
    )
    monkeypatch.setattr(
        config_module, "get_care_api_settings", lambda: SimpleNamespace(environment="development")
    )

    settings = get_settings()

    assert settings.allow_draft_content is True
