"""voice-runner — one worker process per live call.

Phase 1.5: a Pipecat pipeline driven by the laptop's mic/speakers
(``LocalAudioTransport``) instead of a carrier websocket, running a
hardcoded two-node script (greet -> ask -> transcribe -> goodbye). See
``pipeline.py`` for the wiring and README.md for how to run it.
"""

__version__ = "0.1.0"
