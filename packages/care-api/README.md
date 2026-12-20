# care-api

Onboarding, care plans, consent, caregivers, RBAC, and the dashboard BFF.

Phase 1.2 shipped the **database layer**. Phase 1.3 adds the **service layer**
(the business rules, over a plain `Session`) and the **FastAPI HTTP surface** on
top of it. RBAC / real auth is a later phase — see "The acting user" below.

| Path | What it is |
|---|---|
| `src/care_api/db/models.py` | SQLAlchemy 2.0 models — a mirror of `db/schema.sql` |
| `src/care_api/db/enums.py` | Python `StrEnum` per PostgreSQL enum |
| `src/care_api/db/migrations/` | Alembic; `versions/0001_initial_schema.py` is the whole schema |
| `src/care_api/schemas/` | Pydantic v2 — Create+Read for config tables, Read-only for events |
| `src/care_api/config.py` | `Settings` — the two database URLs |
| `src/care_api/services/` | Business logic: onboarding, care-plan capture, caregivers, consent, the ON-06 activation gate. Takes a `Session`, doesn't commit — testable with no server running. |
| `src/care_api/api/` | FastAPI routers over the service layer — thin: parse, call one service function, return its schema. |

## The three database connections

| Setting | Role | Used by | Rights |
|---|---|---|---|
| `DATABASE_URL` | `care_app` | care-api itself | `SELECT, INSERT` on `audit_log`; full DML elsewhere; subject to row-level security (DB-05) — every session must be facility-scoped via `api/deps.py::get_actor_context` |
| `DATABASE_URL_SYSTEM` | `care_system` | scheduler, voice-runner, notifier | same grants as `care_app`, plus `BYPASSRLS` — these are cross-facility system processes with no single "acting user" to scope a request to |
| `DATABASE_URL_MIGRATIONS` | `care` (owner) | Alembic only | everything, incl. `GRANT` / `REVOKE` / `CREATE ROLE` |

`care_app` and `care_system` are both created **by migrations** (`0001` and
`0005` respectively). On a fresh database run the migration (as the owner)
once before the app can connect. `DATABASE_URL_MIGRATIONS` falls back to
`DATABASE_URL` when unset (fine for a throwaway DB where one role owns
everything).

## Running migrations

From the repo root (so `.env` is found):

```bash
make up            # docker compose up postgres + redis, then alembic upgrade head
make migrate       # alembic upgrade head
make migrate-down  # alembic downgrade -1
make revision m="add x"   # autogenerate the next migration
```

Or directly: `uv run alembic -c packages/care-api/alembic.ini upgrade head`.

## Running the API

```bash
cd packages/care-api
uv run uvicorn care_api.api.app:create_app --factory --reload
```

Docs at `/docs`. Every mutating endpoint requires an `X-Acting-User-Id` header
(any UUID) — see "The acting user" below.

`POST /facilities` / `GET /facilities` register and list the facilities patients are
onboarded under — the dashboard onboarding wizard's facility picker uses these; there
is still no update/delete.

## The activation gate (ON-06)

`GET /programmes/{id}/activation-readiness` — read-only, no auth needed — reports
exactly what's blocking activation: `has_activated_components`,
`missing_care_plan_components` (an activated component with no real data behind
it — e.g. `activated_components` says `"medication"` but there's no medication
with a *current* schedule), `contact_number_complete`, and
`missing_consent_purposes`.

`voice_contact` and `data_processing` are always required. `call_recording` is
required unless the programme's `call_config` has `"recording_enabled": false`.
`caregiver_disclosure` is required only once the patient has a registered
caregiver — asking for it before there's anyone to disclose to doesn't make
sense.

`POST /programmes/{id}/activate` re-checks readiness and 409s
(`ActivationBlockedError`, body includes the same readiness detail) if anything
is still missing, or if the programme isn't `draft` (already active, etc.).

## Consent (ON-04, PL-04)

`consents` holds exactly **one row per (patient, purpose)** — current state,
updated in place as it transitions (grant → withdraw → re-grant, ...). It is
**not** an append-only table. The historical trail (who changed what, when, from
what to what) lives in `audit_log` (GV-04: every consent write's `before`/`after`
is recorded there). `POST /consents` refuses a second `granted` write while a
purpose is already granted (`ConsentAlreadyGrantedError`, 409); withdrawing then
re-granting is fine — that's an update, not a duplicate.

## audit_log is append-only (GV-03..05)

Enforced two ways, both in `0001_initial_schema.py`:

1. **Grants** — `care_app` has `SELECT, INSERT` on `audit_log` and nothing else.
2. **Trigger** — `audit_log_no_update` raises on any `UPDATE` / `DELETE`, so even
   an owner-level mistake is blocked.

`ALTER DEFAULT PRIVILEGES` gives `care_app` full DML on *future* ordinary tables.
**A new audit-style table must `REVOKE UPDATE, DELETE` from `care_app` in its own
migration** — the default grant does not know it is special.

Every service-layer mutation writes at least one audit row
(`services/audit.py::record_audit_event`) with the requirement ID in its
`event_type` / the test name that covers it.

## The acting user

Every mutating route depends on `get_actor_user_id`, which reads a required
`X-Acting-User-Id` header. This is an explicit **stand-in for real auth** — there
is no RBAC yet (Phase 4). It records who a caller *claims* to be for the audit
trail; it does not verify them. Swap `api/deps.py::get_actor_user_id` for a real
auth dependency when that phase lands — nothing else needs to change.

Most read routes (`/dashboard/*`, `/patients/*`) resolve that header against a real
`users` row and answer **404** if it does not exist — so on an empty database every
dashboard call 404s, while `GET /facilities` (no user needed) still returns 200.

## Demo data (development only)

    uv run python -m care_api.dev_seed

Creates "Demo Clinic", a clinician with id `00000000-0000-0000-0000-000000000001`
(the dashboard's default acting user, `dashboard/src/api/http.ts`), and one demo
patient on the first number in `TWILIO_ALLOWED_TO_NUMBERS` with an active programme
and voice-contact, data-processing and call-recording consent. Idempotent; refuses to
run unless `ENVIRONMENT=development`. `scripts/start-demo.ps1` runs it for you.

## Tests

`tests/test_models.py` / `test_schemas.py` need no database.
`tests/test_migration.py`, `tests/services/`, and `tests/api/` are DB-backed —
they **skip** cleanly when no database is reachable (CI provides `postgres:16`).
`tests/services/` exercises the business rules directly over a `Session`;
`tests/api/` drives the same rules through the real, unmodified FastAPI app with
`TestClient` — no dependency overrides, so it's proof the actual wiring works,
not just the logic underneath it.
