"""``run_stt`` is a plain async generator method — callable directly, no
pipeline needed. No network: the provider is a fake."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from pipecat.frames.frames import ErrorFrame, TranscriptionFrame

from providers.asr.base import ASRProviderError, TranscriptionResult
from voice_runner import stt as stt_module
from voice_runner.stt import SarvamSegmentedSTTService


class _FakeProvider:
    name = "fake"

    def __init__(self, *, transcript: str = "hello", error: Exception | None = None) -> None:
        self._transcript = transcript
        self._error = error
        self.seen_paths: list[Path] = []
        self.seen_languages: list[str] = []

    def transcribe(self, audio_path: Path, *, language: str) -> TranscriptionResult:
        self.seen_paths.append(audio_path)
        self.seen_languages.append(language)
        if self._error is not None:
            raise self._error
        return TranscriptionResult(transcript=self._transcript, latency_ms=1.0)


def _run_stt(service: SarvamSegmentedSTTService, audio: bytes) -> list:
    async def scenario() -> list:
        return [frame async for frame in service.run_stt(audio)]

    return asyncio.run(scenario())


def test_set_transcription_language_changes_the_language_passed_to_the_provider() -> None:
    provider = _FakeProvider(transcript="bonjour")
    service = SarvamSegmentedSTTService(provider=provider, language="en")

    service.set_transcription_language("hi")
    _run_stt(service, b"fake wav bytes")

    assert provider.seen_languages == ["hi"]


def test_yields_a_transcription_frame_with_the_providers_text() -> None:
    provider = _FakeProvider(transcript="I am fine")
    service = SarvamSegmentedSTTService(provider=provider, language="mr")

    frames = _run_stt(service, b"fake wav bytes")

    assert len(frames) == 1
    assert isinstance(frames[0], TranscriptionFrame)
    assert frames[0].text == "I am fine"
    assert provider.seen_languages == ["mr"]


def test_writes_the_audio_to_a_real_temp_file_and_cleans_it_up() -> None:
    provider = _FakeProvider()
    service = SarvamSegmentedSTTService(provider=provider, language="en")

    _run_stt(service, b"fake wav bytes")

    assert len(provider.seen_paths) == 1
    # transcribe() was called with a path that existed at call time...
    # ...and run_stt has since cleaned it up.
    assert not provider.seen_paths[0].exists()


def test_yields_nothing_on_an_empty_transcript() -> None:
    provider = _FakeProvider(transcript="")
    service = SarvamSegmentedSTTService(provider=provider, language="hi")

    frames = _run_stt(service, b"silence")

    assert frames == []


def test_yields_an_error_frame_on_provider_failure() -> None:
    provider = _FakeProvider(error=ASRProviderError("HTTP 500"))
    service = SarvamSegmentedSTTService(provider=provider, language="mr")

    frames = _run_stt(service, b"fake wav bytes")

    assert len(frames) == 1
    assert isinstance(frames[0], ErrorFrame)
    assert "HTTP 500" in frames[0].error


def test_a_failure_creating_the_temp_file_does_not_try_to_clean_up_a_path_that_never_existed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If the OS-level temp file creation itself fails (disk full, permissions),
    ``tmp_path`` is never assigned — the ``finally`` block's ``is not None``
    guard must not attempt to unlink it (which would otherwise raise a
    confusing AttributeError masking the real OSError)."""
    provider = _FakeProvider()
    service = SarvamSegmentedSTTService(provider=provider, language="en")

    def _raise(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(stt_module.tempfile, "NamedTemporaryFile", _raise)

    async def scenario() -> None:
        with pytest.raises(OSError, match="disk full"):
            async for _ in service.run_stt(b"fake wav bytes"):
                pass

    asyncio.run(scenario())
    assert provider.seen_paths == []
