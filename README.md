# AI Care Companion

A voice platform that telephones discharged patients daily in Marathi, Hindi or English, asks
how they are, reminds them about medication and appointments, records what they report, and
alerts the care team when a clinician-defined rule is met.

**The AI conducts the conversation. The clinician owns every decision.** See `CLAUDE.md`.

---

## Start here

```bash
git init
cp .env.example .env
docker compose up -d
```

Then open this folder in VS Code, start Claude Code, and work through
`docs/prompts.md` from the top. Prompt 1.1 scaffolds the repo.

## What's in here

| Path | What it is |
|---|---|
| `CLAUDE.md` | The rules every Claude Code session inherits. Read this first. |
| `docs/phases.md` | Four build phases. Talk → Ask → Act → Show. |
| `docs/prompts.md` | The exact prompts to paste into Claude Code, in order. |
| `docs/architecture.md` | Full reference: layer split, call flow, data shapes, risks, costs. |
| `db/schema.sql` | The intended schema shape, with the reasoning in comments. |
| `docker-compose.yml` | Postgres, Redis, Temporal for local development. |
| `pyproject.toml` | uv workspace root: shared ruff, mypy and pytest config. |
| `packages/` | The eight Python units (`care-api`, `scheduler`, `voice-runner`, `dialogue-engine`, `rules-engine`, `content-service`, `notifier`, `reporting`). One uv workspace member each. |
| `dashboard/` | React + Vite + TypeScript + TanStack Query SPA. |
| `Makefile` | `make check` runs everything CI runs; `make setup` bootstraps a clone. |

## Working on the code

```bash
# Python — needs uv (https://docs.astral.sh/uv/); it fetches Python 3.12 itself
uv sync --all-packages
uv run pre-commit install
cp .env.example .env    # if you haven't already
make up                  # postgres + redis up, first migration applied
make check               # ruff + mypy + pytest, the CI gate

# Dashboard
cd dashboard && npm install
npm run lint && npm run typecheck && npm run test -- --run && npm run build
```

CI (`.github/workflows/ci.yml`) runs lint, types and tests for both on every push and PR,
including care-api's migration against a real `postgres:16` service.

See [`packages/care-api/README.md`](packages/care-api/README.md) for the database layer:
SQLAlchemy models, the first Alembic migration, and why there are two `DATABASE_URL*` values.

## The four phases

1. **Make it talk** (wk 1–5) — a real call that speaks Marathi and understands the reply, plus
   patient onboarding with consent
2. **Make it ask** (wk 6–11) — the daily check-in conversation: symptoms, medicines, vitals,
   appointments
3. **Make it act** (wk 12–15) — clinician rules, alerts, escalation to caregiver and care team
4. **Make it visible** (wk 16–18) — dashboard, reports, and a 10-patient shadow pilot

## Do this in week one

Three things have external lead time and will block you later if you leave them:

1. **The ASR bake-off.** Place real calls to a Marathi-speaking phone and measure word error
   rate on telephony audio. This is the risk that decides whether the product works — quantify
   it before building on top of it.
2. **DLT/TRAI registration** for outbound calling.
3. **Name the clinician** who will author the content library and sign the rule fixtures, and
   get their time committed. This is the most common reason projects like this slip.

## What Claude Code can't do for you

Accounts and paperwork, placing real phone calls and listening to what comes back, and authoring
the clinical content. It builds the machinery; your clinician supplies the medicine.
