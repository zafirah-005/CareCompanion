# Running the project, start to finish

Windows + PowerShell. The phone-call demo is **dev only**: Twilio never rings anyone except the
numbers you list in `TWILIO_ALLOWED_TO_NUMBERS`.

## A. One-time setup (new machine)

Install: Git, **uv** (`winget install astral-sh.uv`), **Node 20+**, **Docker Desktop**,
**ngrok** (`winget install ngrok.ngrok`).

```powershell
git clone https://github.com/zafirah-005/CareCompanion.git
cd CareCompanion
copy .env.example .env          # then edit .env (below)
uv sync --all-packages
npm --prefix dashboard install
ngrok config add-authtoken <your-ngrok-token>   # once
```

Fill these in `.env` (never commit it — it is git-ignored):

| Key | Value |
|---|---|
| `SARVAM_API_KEY` | your Sarvam key |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER` | from your Twilio console |
| `TWILIO_ALLOWED_TO_NUMBERS` | your own verified phone, `+91…` (comma-separated for more) |
| `ENVIRONMENT` | `development` |
| `ALLOW_DRAFT_CONTENT` | `true` (the seeded content is draft, not clinician-approved) |

A Twilio **trial** account needs call credit, and your phone must be a verified caller ID. It also
plays a short trial message first — press any key when asked.

## B. Start the demo (one command)

```powershell
cd <repo folder>
powershell -ExecutionPolicy Bypass -File scripts\start-demo.ps1
```

It starts Docker, Postgres and Redis, applies the migrations, seeds a demo clinician, facility and
patient, finds or starts the ngrok tunnel, and opens a window each for care-api, voice-runner, the
dashboard and the scheduler. Wait for the **Ready** line, then open <http://localhost:5173>.

Then: **Patients → Demo Patient → Generate call**. The phone rings; answer it.

Leave all the windows open. Closing them stops the demo.

## C. The same thing by hand (if the script fails)

```powershell
docker compose up -d --wait postgres redis
uv run alembic -c packages/care-api/alembic.ini upgrade head
uv run python -m care_api.dev_seed
ngrok http 8765                                         # copy the https URL it prints
```

Then one window each (set the tunnel URL in the voice-runner and scheduler windows first):

```powershell
uv run uvicorn care_api.api.app:create_app --factory --port 8000

$env:PUBLIC_WEBHOOK_BASE_URL = "https://<your-ngrok-url>"
uv run voice-runner-serve

npm --prefix dashboard run dev

$env:PUBLIC_WEBHOOK_BASE_URL = "https://<your-ngrok-url>"
uv run python -m scheduler.dev_caller                   # optional: scheduled calls only
```

## D. During the call

Keypad language menu: **1 = Hindi, 2 = Marathi, 3 = English**. Do not press 1 to mean "yes" — it
switches the call to Hindi. Answer severity questions with a number ("three") or a short sentence.

## E. Stop and troubleshoot

```powershell
docker compose down                                      # stop the database; data is kept
Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"   # start the Docker engine
docker info                                              # prints server details once it is ready
uv run python scripts\end_stuck_call.py                  # end a call stuck "in progress"
```

| Symptom | Likely cause |
|---|---|
| Phone does not ring | No Twilio credit, number not verified, or not in `TWILIO_ALLOWED_TO_NUMBERS` |
| Rings, then silence or hang-up | Tunnel not reaching voice-runner — check ngrok forwards port 8765 |
| Dashboard empty or errors | care-api is not running — check its window |
| `password authentication failed` | Database was rebuilt; run the two migration/seed commands in section C |

**Do not** run `docker compose down -v` (deletes all data).

**Do not** run the database-backed tests with `DATABASE_URL_MIGRATIONS` pointing at the demo
database. Their fixtures drop and rebuild the schema and roles, which wipes the demo data. Use a
throwaway database, or leave the variable unset so those tests skip.

## F. Checks (safe — touch no database)

```powershell
uv run ruff check . ; uv run ruff format --check .
uv run mypy -p care_api -p scheduler -p voice_runner -p dialogue_engine -p rules_engine -p content_service -p notifier -p reporting -p providers
uv run pytest -m guardrail --no-cov
npm --prefix dashboard run lint ; npm --prefix dashboard run test -- --run
```
