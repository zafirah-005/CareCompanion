# bakeoff — offline ASR speech-accuracy harness

Answers one question: **how much does telephony-quality audio hurt transcription
accuracy, per language, per provider?** No telephony account, no live call —
just a folder of recordings.

Standalone project (own `pyproject.toml`/`uv.lock`), not part of the main uv
workspace or CI — it needs `ffmpeg` and a real `SARVAM_API_KEY`, neither of
which CI has.

## Setup

```bash
# ffmpeg must be on PATH
ffmpeg -version

cd scripts/bakeoff
uv sync
```

`SARVAM_API_KEY` is read from the repo-root `.env` (walks up from this
directory to find it — same file `care-api` uses). Nothing here ever prints or
logs the key.

## Adding recordings

Drop files under `samples/<language>/`, one audio file plus one reference
transcript per utterance, same base name:

```
samples/
  mr/
    greeting.wav
    greeting.txt      <- exact transcript, UTF-8, Devanagari is fine
  hi/
    med-reminder.wav
    med-reminder.txt
  en/
    hello.wav
    hello.txt
```

- `<language>` must be `mr`, `hi`, or `en` — the product's three languages.
  Anything else is silently skipped (so a stray `README.md` or `.gitkeep`
  sitting in `samples/` doesn't break discovery).
- Audio: `.wav`, `.mp3`, `.m4a`, `.flac`, or `.ogg` — anything ffmpeg reads.
  Any sample rate/format; the harness normalises everything itself.
- Transcript: plain text, exact words as spoken. This is the ground truth WER
  is measured against — get it right.
- A `.wav` with no matching `.txt` (or an empty one) is **skipped with a
  warning**, not a hard error — build the corpus up incrementally.
- Recordings are never committed (`*.wav`/`*.mp3` are gitignored repo-wide).
  Reference `.txt` files aren't secret and do get committed, so the corpus
  itself is reproducible even if someone needs to re-record.

**Content matters.** Use utterances that actually resemble the product's
calls — symptom words, medicine names, numbers, yes/no, "sakali"/"do goli"
style code-mixed phrases — not generic dictation samples. The bake-off is only
as informative as the corpus.

### Pulling samples from a public dataset instead

`bakeoff-fetch-samples` pulls short clips + transcripts straight into
`samples/mr/`, in **streaming mode** — it iterates the dataset and stops once
it has enough, so it never downloads the whole thing.

```bash
uv run bakeoff-fetch-samples                    # google/fleurs, mr_in, no auth needed
uv run bakeoff-fetch-samples --count 50
uv run bakeoff-fetch-samples --max-duration-seconds 6
```

To use `ai4bharat/IndicVoices` instead: accept its terms on
[huggingface.co/datasets/ai4bharat/IndicVoices](https://huggingface.co/datasets/ai4bharat/IndicVoices),
then `huggingface-cli login` (or set `HF_TOKEN`), then:

```bash
uv run bakeoff-fetch-samples --dataset indicvoices
```

IndicVoices is gated, so its field names in `bakeoff/fetch_samples.py`
(`DATASETS["indicvoices"]`) are best-effort from its dataset card, not
verified against a live pull — if the config/field names have changed, that's
the one place to fix it.

Both datasets prefer clips under 10 seconds (`--max-duration-seconds`) — long
clips are skipped, not truncated, so what you get is always a complete
utterance with its full transcript.

## Running it

```bash
uv run bakeoff                        # both providers, all 3 degradation levels
uv run bakeoff --providers sarvam     # just one
uv run bakeoff --degradation-levels clean,telephony_mulaw
uv run bakeoff --languages mr         # only score languages you actually have samples for
uv run bakeoff --samples-dir /path/to/other/corpus
```

What it does, per utterance × degradation level × provider:

1. **Degrade** (`bakeoff/audio.py`) — `ffmpeg` produces three variants of each
   source file: `clean` (16kHz mono PCM — Sarvam's own recommended rate),
   `telephony_mulaw` and `telephony_gsm` (8kHz mono, encoded through the real
   codec *and decoded back*, so the quantisation/band-limiting artifacts of an
   actual phone line are baked into the samples, not just the sample rate).
2. **Transcribe** (`bakeoff/asr/`) — through `ASRProvider`, an interface
   (`asr/base.py`) so a provider can be swapped without touching anything
   else. `SarvamASRProvider` is real (`POST api.sarvam.ai/speech-to-text`).
   `BhashiniASRProvider` is a stub — it raises `ASRProviderNotImplemented`,
   which the runner turns into one "not implemented" row, not a crash.
3. **Score** (`bakeoff/wer.py`) — corpus-level word error rate per
   `(provider, language, degradation level)` group — total edit distance over
   total reference words across every utterance in the group, not an average
   of per-utterance WER (which over-weights short utterances). Both sides are
   normalised first (lower-cased, punctuation stripped — Devanagari danda
   included, whitespace collapsed) so formatting differences a reference
   corpus happens to include don't get scored as recognition errors.
4. **Log** (`bakeoff/latency.py`) — one line per request in
   `output/latency.jsonl`: provider, language, degradation level, file name,
   latency, success/error. Numbers only — never the transcript.

`CarrierProvider` (`bakeoff/carrier/`) is defined but never called here — see
its docstring. It exists so a later *live-call* bake-off round can plug in
Plivo/Exotel without changing this harness's audio/scoring code.

## Reading the output

**`docs/bakeoff-results.md`** (repo root, git-tracked) — the comparison table:

| Provider | Language | Degradation | Utterances | WER | Mean latency (ms) | p95 latency (ms) | Notes |
|---|---|---|---|---|---|---|---|
| sarvam | en | clean | 1 | 0.0% | 1297 | 1297 | |
| sarvam | en | telephony_mulaw | 1 | 11.1% | 1114 | 1114 | |
| sarvam | en | telephony_gsm | 1 | 0.0% | 1177 | 1177 | |

Read it as: **clean vs. telephony_mulaw/telephony_gsm on the same row-language
is the actual bake-off answer** — how much WER telephony degradation costs, per
provider, per language. `Notes` carries anything that needs attention: a
provider stub, or a count of failed requests (network/HTTP errors — those
utterances aren't in the WER for that group, so a high failure count means the
WER number is unreliable, not that the provider did well).

**`scripts/bakeoff/output/latency.jsonl`** — one JSON object per request, for
anything the summary table doesn't answer (a specific slow file, an error
message for a specific failure). Never commit this — it's gitignored.

**`scripts/bakeoff/output/degraded/<language>/<level>/`** — the actual
degraded WAV files, kept around (also gitignored) so you can *listen* to what
"phone-grade" sounds like, not just see a WER number.

## Picking a provider

This is CLAUDE.md's Phase 1 bake-off (`docs/architecture.md`, Risk #1): Indic
ASR over 8 kHz telephony audio is the risk that decides whether the product
works. Run this against a real corpus — elderly-patient-realistic speech, all
three languages, both degradation levels — before building anything on top of
whichever provider you pick. A handful of TTS-generated samples (like the one
example already in `samples/en/`) proves the harness works; it does not prove
a provider works on real patients.
