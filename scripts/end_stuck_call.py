"""One-time fix: end the call left "In progress" for a patient.

    uv run python scripts/end_stuck_call.py --dry-run   # just show what it would end
    uv run python scripts/end_stuck_call.py             # Demo Patient's latest open call

Gives the call the status its saved answers support (completed if the closing
line was spoken, partial if anything was answered, else disconnected) and sets
its end time. Answers are not touched. Uses DATABASE_URL_SYSTEM from the
environment / .env, so check which database that points at.
"""

from __future__ import annotations

import argparse

from sqlalchemy import select

from care_api.config import get_settings
from care_api.db import make_engine, make_session_factory
from care_api.db.models import CallAttempt, Patient
from voice_runner import persistence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default="Demo Patient")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    engine = make_engine(get_settings().database_url_system)
    try:
        with make_session_factory(engine)() as session:
            call = session.scalars(
                select(CallAttempt)
                .join(Patient, Patient.id == CallAttempt.patient_id)
                .where(Patient.full_name == args.name, CallAttempt.ended_at.is_(None))
                .order_by(CallAttempt.created_at.desc())
                .limit(1)
            ).first()
            if call is None:
                print(f"no open call for {args.name!r} - nothing to do")
                return 0
            print(f"open call {call.id} started {call.started_at}")
            if args.dry_run:
                return 0
            persistence.finalise_disposition(session, call)
            persistence.close_call_attempt(session, call)
            print(f"ended as {call.disposition.value if call.disposition else 'ended'}")
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
