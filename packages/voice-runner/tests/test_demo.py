from __future__ import annotations

from sqlalchemy.orm import Session

from care_api.db.enums import LanguageCode, ProgrammeStatus
from voice_runner.demo import seed_demo_patient


def test_seed_demo_patient_creates_a_patient_with_a_draft_programme(
    db_session: Session, migrated_db: str
) -> None:
    del migrated_db  # ensures the schema is migrated before this runs

    result = seed_demo_patient(db_session, language=LanguageCode.MARATHI)

    assert result.patient.full_name == "Demo Patient"
    assert result.patient.preferred_language is LanguageCode.MARATHI
    assert result.programme.status is ProgrammeStatus.DRAFT
    assert result.programme.patient_id == result.patient.id


def test_seed_demo_patient_honours_the_requested_language(
    db_session: Session, migrated_db: str
) -> None:
    del migrated_db

    result = seed_demo_patient(db_session, language=LanguageCode.ENGLISH)

    assert result.patient.preferred_language is LanguageCode.ENGLISH


def test_seed_demo_patient_can_be_called_twice_without_a_phone_collision(
    db_session: Session, migrated_db: str
) -> None:
    """Regression test: a fixed demo phone number collided with
    patients_phone_active_idx on a second --demo run (found running the CLI
    live) — each call must get its own throwaway number."""
    del migrated_db

    first = seed_demo_patient(db_session, language=LanguageCode.MARATHI)
    second = seed_demo_patient(db_session, language=LanguageCode.MARATHI)

    assert first.patient.phone_e164 != second.patient.phone_e164
