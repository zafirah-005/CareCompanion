from __future__ import annotations

from pathlib import Path

import pytest
from providers.asr.base import TranscriptionResult

from bakeoff import cli
from bakeoff.audio import ffmpeg_available


class _FakeProvider:
    name = "fake"

    def transcribe(self, audio_path: Path, *, language: str) -> TranscriptionResult:
        del audio_path, language
        return TranscriptionResult(transcript="ok", latency_ms=1.0)


def test_build_arg_parser_defaults_point_at_the_project_layout() -> None:
    args = cli._build_arg_parser().parse_args([])
    assert args.samples_dir.name == "samples"
    assert args.output_dir.name == "output"
    assert args.report.name == "bakeoff-results.md"
    assert args.providers == "sarvam,bhashini"
    assert args.languages is None


def test_main_exits_early_when_ffmpeg_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "ffmpeg_available", lambda: False)
    assert cli.main([]) == 1


@pytest.mark.skipif(not ffmpeg_available(), reason="ffmpeg not on PATH")
def test_main_writes_the_report_using_injected_providers(
    monkeypatch: pytest.MonkeyPatch, samples_dir: Path, tmp_path: Path
) -> None:
    monkeypatch.setattr(cli, "_build_providers", lambda names: [_FakeProvider()])
    report_path = tmp_path / "docs" / "bakeoff-results.md"

    exit_code = cli.main(
        [
            "--samples-dir",
            str(samples_dir),
            "--output-dir",
            str(tmp_path / "out"),
            "--report",
            str(report_path),
            "--providers",
            "fake",
        ]
    )

    assert exit_code == 0
    assert report_path.exists()
    assert "fake" in report_path.read_text(encoding="utf-8")


@pytest.mark.skipif(not ffmpeg_available(), reason="ffmpeg not on PATH")
def test_main_scopes_to_the_requested_languages(
    monkeypatch: pytest.MonkeyPatch, samples_dir: Path, tmp_path: Path
) -> None:
    # samples_dir fixture has both mr and hi.
    monkeypatch.setattr(cli, "_build_providers", lambda names: [_FakeProvider()])
    report_path = tmp_path / "report.md"

    exit_code = cli.main(
        [
            "--samples-dir",
            str(samples_dir),
            "--output-dir",
            str(tmp_path / "out"),
            "--report",
            str(report_path),
            "--providers",
            "fake",
            "--languages",
            "mr",
        ]
    )

    assert exit_code == 0
    report_text = report_path.read_text(encoding="utf-8")
    assert "| fake | mr |" in report_text
    assert "| fake | hi |" not in report_text


@pytest.mark.skipif(not ffmpeg_available(), reason="ffmpeg not on PATH")
def test_main_reports_an_empty_corpus_cleanly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(cli, "_build_providers", lambda names: [_FakeProvider()])

    exit_code = cli.main(
        [
            "--samples-dir",
            str(tmp_path / "no-such-dir"),
            "--output-dir",
            str(tmp_path / "out"),
            "--report",
            str(tmp_path / "report.md"),
        ]
    )

    assert exit_code == 1


def test_build_providers_rejects_an_unknown_provider_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "load_credentials", _no_creds)
    with pytest.raises(SystemExit, match="unknown provider"):
        cli._build_providers(["carrier_pigeon"])


def test_build_providers_requires_a_sarvam_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "load_credentials", _no_creds)
    with pytest.raises(SystemExit, match="SARVAM_API_KEY"):
        cli._build_providers(["sarvam"])


def test_build_providers_builds_a_bhashini_stub_without_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli, "load_credentials", _no_creds)
    providers = cli._build_providers(["bhashini"])
    assert providers[0].name == "bhashini"


def test_build_providers_builds_a_real_sarvam_client_when_a_key_is_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli, "load_credentials", _sarvam_creds)
    providers = cli._build_providers(["sarvam"])
    assert providers[0].name == "sarvam"


@pytest.mark.skipif(not ffmpeg_available(), reason="ffmpeg not on PATH")
def test_main_prints_a_discovery_warning_to_stderr(
    monkeypatch: pytest.MonkeyPatch,
    samples_dir: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (samples_dir / "mr" / "orphan.wav").write_bytes(b"x")
    monkeypatch.setattr(cli, "_build_providers", lambda names: [_FakeProvider()])

    exit_code = cli.main(
        [
            "--samples-dir",
            str(samples_dir),
            "--output-dir",
            str(tmp_path / "out"),
            "--report",
            str(tmp_path / "report.md"),
            "--providers",
            "fake",
        ]
    )

    assert exit_code == 0
    assert "orphan.wav" in capsys.readouterr().err


def _no_creds() -> object:
    from bakeoff.config import Credentials

    return Credentials(sarvam_api_key=None, bhashini_user_id=None, bhashini_api_key=None)


def _sarvam_creds() -> object:
    from bakeoff.config import Credentials

    return Credentials(sarvam_api_key="sk_test", bhashini_user_id=None, bhashini_api_key=None)
