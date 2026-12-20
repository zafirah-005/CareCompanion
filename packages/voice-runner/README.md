# voice-runner — one worker process per live call

A real Pipecat pipeline that runs the actual morning check-in dialogue graph
(`dialogue-engine`) over the laptop mic/speakers instead of a real telephony
carrier: language handshake → wellbeing opener → symptom severity questions,
each prompt resolved from the approved content library (`content-service`),
each turn persisted as it happens. No LLM anywhere in this pipeline (CLAUDE.md's
layer rule) — `voice_runner.extraction.HeuristicSlotExtractor` is a
closed-vocabulary, non-model Layer 1, not a stand-in for a real ASR-utterance
understanding model (that's separate, not-yet-built work); the graph itself
(`dialogue_engine.engine.advance`) is a fixed state machine, never a decision.

Pipeline: `LocalAudioTransport` (mic) → `VADProcessor` (Silero) →
`SarvamSegmentedSTTService` (wraps `providers.asr.SarvamASRProvider`, the same
batch client the bake-off validated) → `DialogueGraphProcessor` (the real
graph + content resolution) → `SarvamHttpTTSService` → `LocalAudioTransport`
(speakers).

The same pipeline can also run over a real phone line through Twilio — but
**only as a dev-only harness** (see "Ringing your own phone" below). The
production carriers (Plivo/Exotel) are still not implemented.

## Setup

Part of the main uv workspace — `uv sync --all-packages` from the repo root
covers it. Needs a real `SARVAM_API_KEY` in the repo-root `.env` (same file
`care-api`/`bakeoff` use), and the Postgres stack up (`make up`) with the
`care-api` migration applied (`uv run alembic -c packages/care-api/alembic.ini
upgrade head`) — voice-runner has no tables of its own; it writes directly to
`care-api`'s `call_attempts`/`call_turns`.

Needs a working mic and speakers (Windows: no extra system install — the
`local` extra's `pyaudio` ships a prebuilt wheel).

**Content is still draft** (no clinician has approved any of it yet — see
`content_service.seed`'s module docstrings). As of 2026-09-09, `en`, `mr` and
`hi` are all seeded (mr/hi are machine-translated draft — see
`content_service.seed`'s module docstring for that constraint change);
`clinical_placeholders.py`'s four keys (emergency script, wound care, "is this
normal", missed-dose guidance) are published-source
drafts, not clinician-approved, remain English-only, and aren't wired into
this call anyway. So the demo needs `ALLOW_DRAFT_CONTENT=true`, with any of
`--language en|mr|hi`.

## Running it

```bash
cd packages/voice-runner
ALLOW_DRAFT_CONTENT=true uv run voice-runner --demo --language mr
```

`--demo` seeds a throwaway facility, patient ("Demo Patient") and draft care
programme — a fresh one each run, so nothing to onboard first. `--language`
is `mr`, `hi`, or `en` (defaults to `mr` for `--demo`). To call an
already-onboarded patient instead: `--patient-id <uuid> --programme-id <uuid>`
(defaults to that patient's own `preferred_language` if `--language` is
omitted).

Every draft line the call speaks prints a `[DRAFT CONTENT SPOKEN]` warning to
stderr first, naming the content key and version, so it's never mistaken for
approved wording in a transcript.

**What to say, in order:**

1. `yes` — confirms the language handshake (or say `hindi`/`marathi` to see a
   mid-call language switch attempted — see "Known rough edges" below).
2. Anything non-empty — answers the wellbeing opener (e.g. "I am feeling
   fine today").
3. A number 0–10, spoken as a digit or an English word (e.g. "seven") — the
   pain severity question. Anything else is re-asked, up to the node's
   `max_reasks`, then recorded `not_captured` — never guessed.
4. A number 0–10 — the breathlessness severity question.

The call then speaks a closing line and ends. Try an unrecognised answer
(e.g. mumbling, or a word that isn't a number) on step 3 to see a live
re-ask. Try asking "what dosage should I take?" at any point to see MD-07's
fixed clinical-question refusal, instead of an answer. Ctrl+C stops the call
early at any point.

## Ringing your own phone (dev-only, Twilio)

`voice-runner-call` runs the same check-in over a real phone call. **It is a
developer harness, never a patient path:** Twilio has no India region, so a
call's audio and call records leave India, which CLAUDE.md forbids for patient
data. The code enforces this rather than trusting the README:

- `TwilioCarrierProvider` refuses to start unless `ENVIRONMENT=development`;
- it refuses to dial any number not in `TWILIO_ALLOWED_TO_NUMBERS`
  (comma-separated E.164 — put only your own Twilio-verified number there);
- it always creates a throwaway `--demo` patient, and asks Twilio not to record.

The answer webhook only accepts a request with a valid `X-Twilio-Signature`
for the call this process placed, and the media-stream websocket only accepts
the one-time token that webhook handed out, once.

**Setup** — in the repo-root `.env` (see `.env.example`):

```
TWILIO_ACCOUNT_SID=AC...
TWILIO_AUTH_TOKEN=...
TWILIO_FROM_NUMBER=+1...            # your Twilio number
TWILIO_ALLOWED_TO_NUMBERS=+91...    # your own verified number
PUBLIC_WEBHOOK_BASE_URL=https://<id>.ngrok-free.app   # or pass --public-url
```

To ring an Indian number from a US Twilio number, enable India under Voice →
Settings → Geo permissions in the Twilio console.

**Run** — two terminals:

```bash
ngrok http 8765
```

```bash
cd packages/voice-runner
ALLOW_DRAFT_CONTENT=true uv run voice-runner-call --to +91XXXXXXXXXX --language mr
```

On a Twilio **trial** account the call first plays Twilio's trial notice and
waits for you to press any key — only then does it connect to voice-runner.
After that, say the same things as the local demo above.

**Keypad language menu (CV-10), phone only.** After the handshake question the
call reads a keypad menu, each line in its own language: 1 = Hindi,
2 = Marathi, 3 = English (`dialogue_engine.language_handshake.LANGUAGE_MENU`).
Pressing a key both picks and confirms the language, so the check-in starts
straight away in it; saying `yes`/`hindi`/`marathi` still works exactly as in
the local demo. Any other key re-asks. If you neither speak nor press anything
for 10 s after the menu finishes, the question is asked again; after the
re-ask budget the handshake is recorded `not_captured` and the call carries on
in the patient's language on file. The pressed key is recorded in
`call_turns.raw_asr` as `dtmf:<key>`.

If no media stream
arrives within `--answer-timeout` seconds (default 120) the attempt is recorded
`no_answer`; if Twilio rejects the call it's recorded `unreachable`. Either
way the printed `call_attempt` id works with the SQL below, and
`call_attempts.carrier_call_id` holds Twilio's `CA...` call sid.

## Starting a call from the dashboard (dev-only, Twilio)

The same dev-only harness, as a service, so a call starts from a button instead
of a terminal. `scripts\start-demo.ps1` starts everything; this is what it does
and what you must provide.

```
dashboard  ->  care-api  ->  voice-runner (control port 8766, loopback only)  ->  Twilio
                                             ^
Twilio  ->  your public https URL  ->  voice-runner (public port 8765)
```

- `POST /patients/{id}/calls` (care-api) refuses unless the patient is visible
  to the acting user, has an **active programme** and has granted
  **voice-contact consent**; then voice-runner refuses any number not in
  `TWILIO_ALLOWED_TO_NUMBERS`. A refusal's reason is shown on the button.
- `GET /patients/{id}/calls/{call_id}` returns `calling` until the call ends,
  then its disposition (`completed`, `partial`, `no_answer`, ...), plus every
  answer saved so far.
- Every settled symptom answer is written to `symptom_reports` (linked to the
  patient and the call) the moment it is said, with its three-state capture:
  a refused or un-heard answer is `refused` / `not_captured`, never a number.
  The dashboard's Symptoms tab reads the same rows.
- Only port 8765 goes through the tunnel; it serves Twilio's signed answer
  webhook and the one-time-token media stream, and nothing that can start a
  call. The control port 8766 is bound to 127.0.0.1.

**What you must fill in** (repo-root `.env`; nothing here is invented for you):

| Variable | Where it comes from |
|---|---|
| `SARVAM_API_KEY` | your Sarvam account |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` | Twilio console, Account Info |
| `TWILIO_FROM_NUMBER` | a voice-capable Twilio number you own (E.164) |
| `TWILIO_ALLOWED_TO_NUMBERS` | **your own** verified phone, E.164, comma-separated. Must equal the phone number of the patient you call |
| `PUBLIC_WEBHOOK_BASE_URL` | the tunnel's https URL (below). `start-demo` fills it from ngrok automatically if ngrok is running |
| `ENVIRONMENT` | leave `development` (calling refuses to start otherwise) |
| `ALLOW_DRAFT_CONTENT` | `true` (the content library is still draft) |

`VOICE_RUNNER_URL` is optional (default `http://127.0.0.1:8766`).

**The public https link.** Twilio must reach port 8765 over https.

```powershell
winget install ngrok.ngrok          # once
ngrok config add-authtoken <yours>  # once; token from dashboard.ngrok.com
ngrok http 8765                     # start-demo runs this for you if it is installed
```

Or, with no account: `cloudflared tunnel --url http://localhost:8765`, then put
the `https://...trycloudflare.com` URL it prints in `PUBLIC_WEBHOOK_BASE_URL`
(start-demo only auto-detects ngrok). A free ngrok URL changes every time ngrok
restarts; `start-demo` reads the live one, and warns if `.env` disagrees.

**Run it:** `powershell -ExecutionPolicy Bypass -File scripts\start-demo.ps1`.
It checks `.env` (names only, never values), starts Docker Desktop if needed,
Postgres + Redis, migrations, then opens windows for care-api, voice-runner and
the dashboard, verifies the tunnel reaches voice-runner, and opens
`http://localhost:5173`. Then: **Patients** tab -> pick a patient whose phone is
in `TWILIO_ALLOWED_TO_NUMBERS` and whose programme is activated (onboarding
wizard) -> **Generate call**. On a Twilio *trial* account, press any key when
Twilio's notice plays.

## What to check afterward

The script prints `call_attempt: <uuid>` at startup. Every turn is committed
to `call_turns` as it happens (not batched at the end), so even a
mid-conversation interruption leaves a resumable record:

```sql
select sequence, node_id, raw_asr, capture, reask_count
from call_turns
where call_id = '<uuid from the printed line>'
order by sequence;
```

Expect a `greeting` row, then alternating prompt rows (`raw_asr is null`,
`prompt_content_id`/`prompt_content_version` set — proof the words came from
the content library, never a Python string literal) and answer rows
(`language_handshake`, `wellbeing`, `symptom.pain.severity`,
`symptom.breathlessness.severity`), then `closing`.

## Known rough edges

- **mr/hi content is machine-translated draft, not clinician-reviewed.**
  Saying "hindi"/"marathi"/"english" mid-call triggers a real language switch
  in the dialogue graph, and the next line now resolves (as draft) in any of
  the three languages. `clinical_placeholders.py`'s four keys are the
  exception: they stay English-only pending clinician authorship, but they
  aren't reachable from this call — `refusal.clinical_question` (which is
  seeded in all three languages) is MD-07's only fixed response.
- **`HeuristicSlotExtractor` is a closed-vocabulary stand-in for Layer 1**,
  not an LLM-backed extractor (none exists in this repo yet). It recognises a
  small fixed set of refusal/language-switch/clinical-question phrases and a
  best-effort number parse; anything else is `NotUnderstood`. Real free-form
  speech understanding is separate, not-yet-built work.
- **Batch STT, not streaming**: `SegmentedSTTService` buffers a whole
  VAD-detected utterance and transcribes it in one request — no interim
  results.
- **Sarvam's default TTS model is stale in Pipecat 1.8.1**: the library's
  hardcoded default (`bulbul:v2`) is rejected by Sarvam's live API as
  deprecated. `pipeline.py` pins `model="bulbul:v3"` explicitly — verified
  against the real API, not assumed from the library's docstring (which still
  says `bulbul:v3-beta`).
