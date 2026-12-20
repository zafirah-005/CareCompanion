from __future__ import annotations

from pathlib import Path

import pytest

from providers.asr.base import ASRProviderNotImplemented
from providers.asr.bhashini import BhashiniASRProvider


def test_transcribe_is_a_stub(make_wav: Path) -> None:
    provider = BhashiniASRProvider()
    with pytest.raises(ASRProviderNotImplemented, match="stub"):
        provider.transcribe(make_wav(), language="hi")


def test_accepts_credentials_for_when_it_is_implemented() -> None:
    provider = BhashiniASRProvider(user_id="u", api_key="k")
    assert provider.name == "bhashini"
