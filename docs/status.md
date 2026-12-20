# Project status

Last updated 2026-09-02, end of day. Written so anyone — including me tomorrow —
can pick this up without re-reading every prior session.

**Where we are:** Phase 1 ("Make it talk", `docs/phases.md`) is functionally done —
data layer, onboarding API, a real (if minimal) voice pipeline, and now a dashboard UI
to actually drive onboarding. Nothing from Phase 2 onward has started. The single
biggest open risk is still Marathi ASR quality on real telephony audio, and the
bake-off that's supposed to settle it is only a third done (see below).

**Repo state right now:** the dashboard onboarding work (this session) is **not
committed**. `git status` shows modified files under `dashboard/src/` and
`packages/care-api/` plus new untracked files (`dashboard/src/api/`,
`dashboard/src/onboarding/`, `packages/care-api/src/care_api/{api/routers,services}/facilities.py`
+ their tests). Review and commit before doing anything else tomorrow — don't start
new work on top of an uncommitted tree.

---

## Built and working

Verified, not just written — each item below was actually run, not just typechecked.

**Data layer** (`packages/care-api/src/care_api/db/`) — full Postgres schema (28
tables) as one Alembic migration (`0001_initial_schema.py`). Two DB roles: `care`
(owner, Alembic-only) and `care_app` (application, `SELECT+INSERT` only on
`audit_log` — enforced by grants *and* a trigger, so even an owner-level mistake is
blocked). `make up` brings up Postgres+Redis and applies the migration.

**Onboarding API** (`packages/care-api`) — patient registration, care-plan capture
(medications+schedules, diet/hydration/activity/physiotherapy, vitals config,
appointments), caregiver register, per-purpose consent, and the ON-06 activation
gate that blocks a programme until care plan + contact number + consent are all
complete. Plus, as of today, `POST`/`GET /facilities` (was missing — see "Today's
work" below). **142 tests pass, 100% branch coverage, ruff/mypy clean**
(`make check` from repo root). Run it: `cd packages/care-api && uv run uvicorn
care_api.api.app:create_app --factory --reload`, docs at `/docs`.

**Dashboard onboarding wizard** (`dashboard/src/onboarding/`, built today) — a
5-step wizard against the real API: patient details → care plan → caregiver →
consent → review-and-activate. The Activate button is disabled until a live
`GET .../activation-readiness` call says ready, and blocking reasons are shown in
plain language (`activationReadinessText.ts`), not requirement codes. Verified live:
walked the entire flow via curl against a running server (facility → patient →
medication+schedule → diet entry → vitals → appointment → caregiver → all four
consents → activate, watched `status` flip `draft` → `active`), and confirmed the
Vite dev proxy actually reaches care-api. 15 dashboard tests pass, lint/typecheck/
build clean. Run it: `care-api` running (above) + `cd dashboard && npm run dev`,
open `http://localhost:5173`. Rest of the dashboard (patient list, alerts, RBAC) is
intentionally not built — that's Phase 4.

**voice-runner walking skeleton** (`packages/voice-runner`) — a real Pipecat
pipeline: local mic/speakers → Silero VAD → Sarvam STT → a **hardcoded** two-turn
script (greet → ask one question → transcribe → goodbye) → Sarvam TTS. No telephony
account, so it runs over the laptop's own mic instead of a carrier call. Every turn
is committed to `call_turns` as it's captured, not batched — proven by killing the
process mid-call and finding the greeting/question rows already durable. Two real
bugs were caught only by actually running it live (not by tests): Pipecat 1.8.1's
default Sarvam TTS model is deprecated server-side (pinned `bulbul:v3` explicitly),
and `--demo` originally reused one fixed phone number, colliding with itself on a
second run. Run it: `cd packages/voice-runner && uv run voice-runner --demo
--language mr`, then speak an answer after the question plays.

**ASR bake-off harness** (`scripts/bakeoff`) — real, working infrastructure:
ffmpeg-based telephony degradation (clean / mulaw / GSM), a verified Sarvam STT
integration, WER scoring, latency logging, and a puller for real Marathi clips from
`google/fleurs`. 63 tests pass. **But the actual bake-off is incomplete** — see
"Not started" below; what's built is the harness, not the finished comparison.

**Shared provider interfaces** (`packages/providers`) — `ASRProvider` and
`CarrierProvider` as `Protocol`s, one real implementation (`SarvamASRProvider`,
verified against live Sarvam), everything else behind the interface so a provider
swap is a config change. This is what CLAUDE.md's "every external provider sits
behind an interface" actually looks like in code.

---

## Stubbed or fake — real code, but not the real thing

Each of these will keep working exactly as-is; they're flagged so nobody mistakes
them for finished, and so it's obvious what to replace when the real version lands.

- **The dialogue script in voice-runner is a hardcoded Python f-string**
  (`voice_runner/dialogue.py`), not the content library and not a decision graph.
  One fixed question, no branching, no re-ask policy. This is explicitly what
  Phase 1.5 was scoped to be — the real thing is `dialogue-engine` (2.1) +
  `content-service` (2.2).
- **Consent notice text in the dashboard is placeholder copy**
  (`dashboard/src/onboarding/consentNotices.ts`, `notice_version: "v1-placeholder"`).
  Basic, honest sentences in English/Hindi/Marathi, but **not reviewed legal/DPDP
  text** — see "Blocked on decisions" below. The mechanism (show the right
  notice for the right language, record the version) is real; the words aren't.
- **Caregiver "information categories" vocabulary is invented**
  (`dashboard/src/onboarding/constants.ts::CAREGIVER_CATEGORIES` — medication,
  vitals, symptoms, appointments, alerts). Nothing in the codebase defines this
  vocabulary anywhere; I picked a plausible set so the UI had something to offer.
  Needs a real product decision.
- **Care-activity "target" content is free-text notes, not structured data**
  (diet/hydration/activity/physiotherapy in the dashboard just capture a notes
  string). `care_plan.py` deliberately leaves this shape generic until "the phase
  that implements that component" — so this is honest, not a shortcut, but it means
  there's no structured hydration target in ml, no structured exercise duration,
  etc. yet.
- **`CarrierProvider` is entirely unimplemented** (`providers/carrier/stub.py`
  raises `NotImplementedError`). Every call so far has been over a laptop mic, never
  a real phone line.
- **Auth is a named stand-in everywhere, not real.** `X-Acting-User-Id` (backend,
  `api/deps.py::get_actor_user_id`) and its dashboard counterpart
  (`http.ts::ACTING_USER_ID`, a fixed placeholder UUID) record who a caller *claims*
  to be for the audit trail — they verify nothing. Real auth is Phase 4.
- **Bake-off results are Sarvam-only, Marathi-only, and synthetic degradation only**
  — see "Not started."

---

## Not started

- **`dialogue-engine`, `content-service`, `rules-engine`, `notifier`, `reporting`,
  `scheduler`** — all six packages are still exactly the Phase-1.1 scaffold (one
  `__init__.py` each, no logic). Nothing from Phase 2, 3, or 4 has been built.
- **The rest of the Phase 1 bake-off.** `docs/phases.md`'s own bar is: real calls
  through *both* Plivo and Exotel, ASR run through *Sarvam, Bhashini, and a
  self-hosted AI4Bharat model*, on real telephony audio. What exists is Sarvam only,
  Marathi only, on *ffmpeg-simulated* telephony degradation of clean recordings —
  useful signal (17.4% clean → 20.1% GSM WER, `docs/bakeoff-results.md`), but not
  the real answer, and Hindi/English aren't measured at all yet.
- **Terraform / AWS footprint.** No `.tf` files exist anywhere in the repo. Nothing
  is deployed; everything so far runs against local Docker Postgres/Redis. The
  ap-south-1-only CI guardrail described in `docs/phases.md` doesn't exist yet
  either.
- **Temporal.** `scheduler` is empty; `TEMPORAL_ADDRESS` in `.env.example` is an
  unused placeholder. No call-scheduling workflow exists — voice-runner is only
  ever started by hand right now.
- **Golden-transcript test harness and the guardrail red-team suite** (both
  explicitly called out in `CLAUDE.md`'s test gates) — neither exists yet, because
  there's no real dialogue to test against.
- **DLT/TRAI registration** — no evidence of this being started anywhere in the
  repo (no tracking doc, no reference). `docs/architecture.md` says to start this
  in week 1; flagging that it may already be late.

---

## Blocked on open decisions

1. **Telephony carrier account.** `PLIVO_AUTH_ID`/`AUTH_TOKEN`/`FROM_NUMBER` and the
   Exotel equivalents are blank in `.env.example`. Can't place a single real call,
   receive a webhook, or run the "real calls through both carriers" bake-off round
   until at least one account + number exists.
2. **DLT/TRAI registration.** Needs a registered business entity; has
   external lead time `docs/architecture.md` flags as able to block a launch date
   on its own. Needs to start now, not when Phase 3 begins.
3. **DPDP consent-notice wording, in Marathi/Hindi/English.** The dashboard ships
   working placeholder text today (see above) precisely so this isn't a blocker for
   building the mechanism — but no real patient should see it. Needs
   legal/compliance sign-off on exact wording per consent purpose, per language.
4. **The clinical content library itself** (`docs/architecture.md` Risk #2: "clinical
   content is an external dependency"). Stated deadlines were provisional English
   content by week 4, translations by week 8 — worth confirming those dates are
   still realistic, since `content-service` hasn't started and Phase 2 needs this
   content to build against.
5. **Call-recording retention policy.** `RECORDINGS_RETENTION_DAYS` is deliberately
   blank in `.env.example` ("policy decision — do not guess it"). `call_recording`
   consent is already wired up end-to-end in the dashboard, but there's nowhere real
   to point it without a retention decision and a bucket.
6. **Bhashini / self-hosted AI4Bharat access.** The bake-off harness supports both
   (`providers/asr/bhashini.py` is a working stub, the self-hosted path isn't built
   at all) but neither has been run — Bhashini needs API credentials, self-hosting
   needs an infra decision. Needed to actually finish Risk #1's comparison rather
   than deciding on Sarvam by default.
7. **Caregiver information-category vocabulary** (see "Stubbed or fake" above) — a
   product decision, not urgent, but worth resolving before Phase 3's notifier
   needs to filter caregiver disclosures by real categories.

---

## Suggested next step

Commit today's dashboard/facilities work first. Then, per `docs/prompts.md`, the
next planned phase is **2.1 — Dialogue engine**: the deterministic flow graph, slot
store, and re-ask policy that voice-runner's hardcoded script is standing in for.
Before starting it, though, items 3 and 4 above (consent wording, content library)
are worth resolving now — Phase 2 is where fake content stops being
harmless.
