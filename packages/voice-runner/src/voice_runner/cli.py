"""``uv run voice-runner`` — see README.md for the exact command and what to say."""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from collections.abc import Sequence

import aiohttp
from pipecat.workers.runner import WorkerRunner
from sqlalchemy.orm import Session

from care_api.config import get_settings as get_care_api_settings
from care_api.db import make_engine, make_session_factory
from care_api.db.enums import LanguageCode
from care_api.db.models import CallAttempt, Patient
from content_service.config import get_settings as get_content_service_settings
from content_service.seed.run import seed_all
from providers.asr.sarvam import SarvamASRProvider
from voice_runner import demo, persistence
from voice_runner.config import get_settings as get_voice_runner_settings
from voice_runner.pipeline import build_pipeline

# Developer console help for the local-mic demo — never spoken to a patient, so
# it is not content-library text.
_DEMO_CHEAT_SHEET = """\
What to say (one call: it starts in --language and follows whatever you say):
  Language question : "हो" / "हां चलेगा" / "चालेल"  = yes, keep this language
                      "हिंदी"  = switch to Hindi     "इंग्लिश" / "English" = switch to English
                      "मराठी"  = switch to Marathi
  Wellbeing         : anything, e.g. "ठीक है" / "I am fine"
  Pain, breathless  : a number 0-10, e.g. "सात" / "seven" / "7"
  Medical question  : "what dosage should I take?" -> fixed refusal, never answered
"""


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="voice-runner", description=__doc__)
    parser.add_argument(
        "--demo",
        action="store_true",
        help="create a throwaway demo patient instead of --patient-id/--programme-id",
    )
    parser.add_argument("--patient-id", type=uuid.UUID)
    parser.add_argument("--programme-id", type=uuid.UUID)
    parser.add_argument(
        "--language",
        choices=[lang.value for lang in LanguageCode],
        default=None,
        help="overrides the patient's preferred_language (default: mr for --demo)",
    )
    return parser


async def _resolve_patient(
    args: argparse.Namespace, session: Session
) -> tuple[uuid.UUID, uuid.UUID, str, LanguageCode] | None:
    """Returns (patient_id, programme_id, patient_name, language), or None on error
    (the error is already printed to stderr)."""
    if args.demo:
        language = LanguageCode(args.language) if args.language else LanguageCode.MARATHI
        result = demo.seed_demo_patient(session, language=language)
        return (
            result.patient.id,
            result.programme.id,
            result.patient.full_name,
            result.patient.preferred_language,
        )

    if not args.patient_id or not args.programme_id:
        print(
            "either --demo or both --patient-id and --programme-id are required",
            file=sys.stderr,
        )
        return None

    patient = session.get(Patient, args.patient_id)
    if patient is None:
        print(f"patient {args.patient_id} not found", file=sys.stderr)
        return None

    language = LanguageCode(args.language) if args.language else patient.preferred_language
    return patient.id, args.programme_id, patient.full_name, language


async def _run(args: argparse.Namespace) -> int:
    care_api_settings = get_care_api_settings()
    voice_runner_settings = get_voice_runner_settings()
    content_service_settings = get_content_service_settings()
    if not voice_runner_settings.sarvam_api_key:
        print("SARVAM_API_KEY is not set (check .env at the repo root)", file=sys.stderr)
        return 1

    # DB-05: care_system (BYPASSRLS), not care_app — voice-runner places/records
    # calls for whichever patient it's currently handling, with no single
    # "acting user" a facility-scoped RLS session could be built around (see
    # care_api.config.Settings.database_url_system's docstring).
    engine = make_engine(care_api_settings.database_url_system)
    session = make_session_factory(engine)()
    asr_provider = SarvamASRProvider(voice_runner_settings.sarvam_api_key)

    try:
        # Nothing else seeds the approved-content library for a local run — care-api's
        # migrations create the schema, not the rows. seed_all is idempotent (see its
        # docstring), so it's safe to call on every invocation rather than requiring a
        # separate one-time setup step.
        seed_all(session)
        session.commit()

        resolved = await _resolve_patient(args, session)
        if resolved is None:
            return 1
        patient_id, programme_id, patient_name, language = resolved

        async with aiohttp.ClientSession() as http_session:
            handle = build_pipeline(
                session=session,
                asr_provider=asr_provider,
                sarvam_api_key=voice_runner_settings.sarvam_api_key,
                aiohttp_session=http_session,
                patient_id=patient_id,
                programme_id=programme_id,
                patient_name=patient_name,
                language=language,
                environment=care_api_settings.environment,
                allow_draft_content=content_service_settings.allow_draft_content,
            )
            print(f"call_attempt: {handle.call_attempt_id}")
            if args.demo:
                print(_DEMO_CHEAT_SHEET)
            print("Listening — say something after the question. Ctrl+C to stop early.")

            runner = WorkerRunner(handle_sigint=sys.platform != "win32")
            await runner.add_workers(handle.worker)
            await runner.run()

            call = session.get(CallAttempt, handle.call_attempt_id)
            if call is not None:  # pragma: no branch - always true; opened in this same run
                persistence.close_call_attempt(session, call)

        return 0
    finally:
        asr_provider.close()
        session.close()
        engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    return asyncio.run(_run(args))


if __name__ == "__main__":  # pragma: no cover - exercised via the console script
    raise SystemExit(main())
