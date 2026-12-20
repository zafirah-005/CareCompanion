# ASR bake-off results

Generated 2026-09-01T17:20:21+00:00 by `scripts/bakeoff`. WER is corpus-level (total edits / total reference words), not an average of per-utterance WER. Regenerate with `uv run bakeoff run`.

| Provider | Language | Degradation | Utterances | WER | Mean latency (ms) | p95 latency (ms) | Notes |
|---|---|---|---|---|---|---|---|
| sarvam | mr | clean | 30 | 17.4% | 780 | 1292 |  |
| sarvam | mr | telephony_gsm | 30 | 20.1% | 634 | 1050 |  |
| sarvam | mr | telephony_mulaw | 30 | 18.7% | 681 | 1020 |  |
