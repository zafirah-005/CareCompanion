"""bakeoff — offline ASR speech-accuracy harness.

Degrades sample audio to telephony quality (8kHz mono, mu-law and GSM), runs
each variant through one or more ASRProvider implementations, scores word
error rate per (provider, language, degradation level), and writes the
comparison table to docs/bakeoff-results.md. See README.md for usage.
"""

__version__ = "0.1.0"
