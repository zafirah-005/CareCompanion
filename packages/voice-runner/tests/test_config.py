from __future__ import annotations

from pathlib import Path

import pytest

from voice_runner.config import Settings, _find_dotenv, get_settings


def test_find_dotenv_walks_up_to_the_nearest_file(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    nested = root / "a" / "b"
    nested.mkdir(parents=True)
    (root / ".env").write_text("X=1", encoding="utf-8")

    assert _find_dotenv(nested) == root / ".env"


def test_settings_reads_sarvam_api_key_from_a_real_env_var(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("voice_runner.config.PACKAGE_DIR", tmp_path)
    monkeypatch.setenv("SARVAM_API_KEY", "sk_from_env")

    assert Settings().sarvam_api_key == "sk_from_env"


def test_settings_defaults_to_none_without_a_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("voice_runner.config.PACKAGE_DIR", tmp_path)
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)

    assert Settings(_env_file=None).sarvam_api_key is None


def test_get_settings_returns_a_settings_instance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("voice_runner.config.PACKAGE_DIR", tmp_path)
    monkeypatch.setenv("SARVAM_API_KEY", "sk_from_get_settings")

    assert get_settings().sarvam_api_key == "sk_from_get_settings"


def test_settings_reads_the_dev_only_twilio_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("voice_runner.config.PACKAGE_DIR", tmp_path)
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC_test")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "token_test")
    monkeypatch.setenv("TWILIO_FROM_NUMBER", "+15005550006")
    monkeypatch.setenv("TWILIO_ALLOWED_TO_NUMBERS", "+919800000001")

    settings = Settings(_env_file=None)

    assert settings.twilio_account_sid == "AC_test"
    assert settings.twilio_auth_token == "token_test"
    assert settings.twilio_from_number == "+15005550006"
    assert settings.twilio_allowed_to_numbers == "+919800000001"


def test_twilio_settings_default_to_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "TWILIO_ACCOUNT_SID",
        "TWILIO_AUTH_TOKEN",
        "TWILIO_FROM_NUMBER",
        "TWILIO_ALLOWED_TO_NUMBERS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("voice_runner.config.PACKAGE_DIR", tmp_path)

    settings = Settings(_env_file=None)

    assert settings.twilio_account_sid is None
    assert settings.twilio_allowed_to_numbers is None
