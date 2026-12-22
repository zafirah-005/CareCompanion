"""KQ-02: the proof this path never reaches the model — same two proofs as
``test_clinical_routing.py`` (structural signature + behavioural determinism),
applied to the "no approved source" refusal instead.
"""

from __future__ import annotations

import inspect
import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from care_api.db.enums import LanguageCode
from care_api.db.models import AuditLog, ContentGap, Facility, Patient
from content_service.no_approved_source import NO_APPROVED_SOURCE_KEY, handle_no_approved_source
from content_service.seed.run import seed_all

_WEATHER_QUESTION = "will it rain tomorrow?"
_STOCK_QUESTION = "which stock should I buy?"
_JOKE_QUESTION = "tell me a joke"


@pytest.fixture
def patient_id(db_session: Session, migrated_db: str) -> uuid.UUID:
    del migrated_db
    facility = Facility(name="Test Clinic")
    db_session.add(facility)
    db_session.flush()
    # DB-05: row-level security (migration 0005) rejects a patient insert from the
    # care_app role until the facility context is set, as production does per request.
    db_session.execute(
        text("SELECT set_config('app.current_facility_id', :fid, true)"),
        {"fid": str(facility.id)},
    )
    patient = Patient(
        facility_id=facility.id,
        full_name="Asha Patil",
        phone_e164="+919812345678",
        preferred_language=LanguageCode.ENGLISH,
    )
    db_session.add(patient)
    db_session.flush()
    return patient.id


def test_the_signature_has_no_model_or_provider_parameter() -> None:
    params = set(inspect.signature(handle_no_approved_source).parameters)

    assert params == {
        "session",
        "question_verbatim",
        "language",
        "environment",
        "allow_draft_content",
        "patient_id",
        "call_id",
    }


def test_the_response_is_byte_identical_regardless_of_the_question_asked(
    db_session: Session, migrated_db: str
) -> None:
    del migrated_db
    seed_all(db_session)

    responses = {
        handle_no_approved_source(
            db_session,
            question_verbatim=question,
            language=LanguageCode.ENGLISH,
            environment="development",
            allow_draft_content=True,
        ).body
        for question in (_WEATHER_QUESTION, _STOCK_QUESTION, _JOKE_QUESTION)
    }

    assert len(responses) == 1


def test_the_response_matches_the_seeded_fixed_content(
    db_session: Session, migrated_db: str
) -> None:
    del migrated_db
    seed_all(db_session)

    resolved = handle_no_approved_source(
        db_session,
        question_verbatim=_WEATHER_QUESTION,
        language=LanguageCode.ENGLISH,
        environment="development",
        allow_draft_content=True,
    )

    assert resolved.key == NO_APPROVED_SOURCE_KEY
    assert "don't have an approved answer" in resolved.body


def test_every_call_writes_a_content_gap_routed_to_the_clinician(
    db_session: Session, migrated_db: str, patient_id: uuid.UUID
) -> None:
    del migrated_db
    seed_all(db_session)

    handle_no_approved_source(
        db_session,
        question_verbatim=_STOCK_QUESTION,
        language=LanguageCode.ENGLISH,
        environment="development",
        allow_draft_content=True,
        patient_id=patient_id,
    )

    gap = db_session.execute(
        select(ContentGap).where(ContentGap.patient_id == patient_id)
    ).scalar_one()
    assert gap.routed_to == "clinician"
    assert gap.question_verbatim == _STOCK_QUESTION
    assert gap.language is LanguageCode.ENGLISH


def test_every_call_writes_exactly_one_audit_row(
    db_session: Session, migrated_db: str, patient_id: uuid.UUID
) -> None:
    del migrated_db
    seed_all(db_session)

    handle_no_approved_source(
        db_session,
        question_verbatim=_JOKE_QUESTION,
        language=LanguageCode.ENGLISH,
        environment="development",
        allow_draft_content=True,
        patient_id=patient_id,
    )

    entries = (
        db_session.execute(
            select(AuditLog).where(
                AuditLog.patient_id == patient_id,
                AuditLog.event_type == "question.routed_to_clinician",
            )
        )
        .scalars()
        .all()
    )
    assert len(entries) == 1
    assert entries[0].actor_kind == "system"
    assert entries[0].subject_table == "content_gaps"
