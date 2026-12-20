"""TTS provider implementations behind the shared TTSProvider interface."""

from providers.tts.base import SynthesisResult, TTSProvider, TTSProviderError
from providers.tts.sarvam import SarvamTTSProvider

__all__ = [
    "SarvamTTSProvider",
    "SynthesisResult",
    "TTSProvider",
    "TTSProviderError",
]
