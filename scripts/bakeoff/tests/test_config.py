from __future__ import annotations

from pathlib import Path

import pytest

from bakeoff.config import _find_dotenv, load_credentials


def test_find_dotenv_walks_up_to_the_nearest_file(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    nested = root / "a" / "b"
    nested.mkdir(parents=True)
    (root / ".env").write_text("X=1", encoding="utf-8")

    assert _find_dotenv(nested) == root / ".env"


def test_load_credentials_prefers_a_real_env_var_over_the_dotenv_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".env").write_text("SARVAM_API_KEY=from-dotenv\n", encoding="utf-8")
    monkeypatch.setattr("bakeoff.config.PROJECT_DIR", tmp_path)
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    monkeypatch.delenv("BHASHINI_USER_ID", raising=False)
    monkeypatch.delenv("BHASHINI_API_KEY", raising=False)

    creds = load_credentials()
    assert creds.sarvam_api_key == "from-dotenv"
    assert creds.bhashini_user_id is None

    monkeypatch.setenv("SARVAM_API_KEY", "from-real-env")
    creds = load_credentials()
    assert creds.sarvam_api_key == "from-real-env"


def test_load_credentials_treats_an_empty_string_as_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("bakeoff.config.PROJECT_DIR", tmp_path)
    monkeypatch.setenv("SARVAM_API_KEY", "")

    assert load_credentials().sarvam_api_key is None
