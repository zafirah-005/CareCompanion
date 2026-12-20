"""DB-backed: every function here commits immediately (see persistence.py's
docstring on why) — verified by re-reading with a second, independent engine."""

from __future__ import annotations

import datetime
import uuid

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from care_api.db.enums import CallDirection, CallDisposition, CaptureState, LanguageCode
from care_api.db.models import (
    CallAttempt,
    CallTurn,
    CareProgramme,
    Facility,
    Patient,
    SymptomReport,
)
from voice_runner.persistence import (
    close_call_attempt,
    finalise_disposition,
    open_call_attempt,
    record_turn,
    set_carrier_call_id,
    set_disposition,
)


@pytest.fixture
def seeded_patient_and_programme(db_session: Session) -> tuple[uuid.UUID, uuid.UUID]:
    facility = Facility(name="Test Clinic")
    db_session.add(facility)
    db_session.flush()
    patient = Patient(
        facility_id=facility.id,
        full_name="Test Patient",
        phone_e164="+919000000001",
        preferred_language=LanguageCode.MARATHI,
    )
    db_session.add(patient)
    db_session.flush()
    programme = CareProgramme(patient_id=patient.id, starts_on="2026-09-01", ends_on="2026-10-01")
    db_session.add(programme)
    db_session.commit()
    return patient.id, programme.id


def test_open_call_attempt_creates_an_outbound_stub_checkin(
    db_session: Session, migrated_db: str, seeded_patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    patient_id, programme_id = seeded_patient_and_programme

    attempt = open_call_attempt(
        db_session, patient_id=patient_id, programme_id=programme_id, language=LanguageCode.MARATHI
    )

    # Re-read with an independent connection — proves it was actually committed,
    # not just visible within db_session's own uncommitted transaction.
    engine = create_engine(migrated_db)
    with engine.connect() as conn:
        row = conn.execute(
            select(
                CallAttempt.direction,
                CallAttempt.purpose,
                CallAttempt.language_used,
                CallAttempt.started_at,
            ).where(CallAttempt.id == attempt.id)
        ).one()
    engine.dispose()

    assert row.direction is CallDirection.OUTBOUND
    assert row.purpose == "stub_checkin"
    assert row.language_used is LanguageCode.MARATHI
    assert row.started_at is not None


def test_record_turn_is_committed_immediately(
    db_session: Session, migrated_db: str, seeded_patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    patient_id, programme_id = seeded_patient_and_programme
    attempt = open_call_attempt(
        db_session, patient_id=patient_id, programme_id=programme_id, language=LanguageCode.MARATHI
    )

    record_turn(db_session, call_id=attempt.id, sequence=1, node_id="greeting")
    record_turn(
        db_session,
        call_id=attempt.id,
        sequence=2,
        node_id="answer",
        raw_asr="I am fine",
        capture=CaptureState.VALUE,
    )

    engine = create_engine(migrated_db)
    with engine.connect() as conn:
        rows = conn.execute(
            select(CallTurn.sequence, CallTurn.node_id, CallTurn.raw_asr, CallTurn.capture)
            .where(CallTurn.call_id == attempt.id)
            .order_by(CallTurn.sequence)
        ).all()
    engine.dispose()

    assert [(r.sequence, r.node_id, r.raw_asr, r.capture) for r in rows] == [
        (1, "greeting", None, CaptureState.NOT_CAPTURED),
        (2, "answer", "I am fine", CaptureState.VALUE),
    ]


def test_close_call_attempt_sets_ended_at(
    db_session: Session, seeded_patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    patient_id, programme_id = seeded_patient_and_programme
    attempt = open_call_attempt(
        db_session, patient_id=patient_id, programme_id=programme_id, language=LanguageCode.HINDI
    )
    assert attempt.ended_at is None

    closed = close_call_attempt(db_session, attempt)

    assert closed.ended_at is not None


def test_set_carrier_call_id_and_disposition_are_committed_immediately(
    db_session: Session,
    migrated_db: str,
    seeded_patient_and_programme: tuple[uuid.UUID, uuid.UUID],
) -> None:
    """The dev-only Twilio harness records the carrier's call sid as soon as
    it's known, and CM-07's disposition for an attempt that never connected."""
    patient_id, programme_id = seeded_patient_and_programme
    attempt = open_call_attempt(
        db_session, patient_id=patient_id, programme_id=programme_id, language=LanguageCode.HINDI
    )

    set_carrier_call_id(db_session, attempt, "CA123")
    set_disposition(db_session, attempt, CallDisposition.NO_ANSWER)

    independent = create_engine(migrated_db)
    try:
        with Session(independent) as other:
            row = other.execute(
                select(CallAttempt.carrier_call_id, CallAttempt.disposition).where(
                    CallAttempt.id == attempt.id
                )
            ).one()
    finally:
        independent.dispose()
    assert row == ("CA123", CallDisposition.NO_ANSWER)


def _call(db_session: Session, ids: tuple[uuid.UUID, uuid.UUID]) -> CallAttempt:
    patient_id, programme_id = ids
    return open_call_attempt(
        db_session, patient_id=patient_id, programme_id=programme_id, language=LanguageCode.ENGLISH
    )


def test_finalise_disposition_is_completed_once_the_closing_line_was_spoken(
    db_session: Session, seeded_patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    call = _call(db_session, seeded_patient_and_programme)
    record_turn(db_session, call_id=call.id, sequence=1, node_id="closing")

    assert finalise_disposition(db_session, call).disposition is CallDisposition.COMPLETED


def test_finalise_disposition_is_partial_when_it_stopped_after_an_answer(
    db_session: Session, seeded_patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    call = _call(db_session, seeded_patient_and_programme)
    record_turn(
        db_session,
        call_id=call.id,
        sequence=1,
        node_id="symptom.pain.severity",
        raw_asr="seven",
        capture=CaptureState.VALUE,
    )

    assert finalise_disposition(db_session, call).disposition is CallDisposition.PARTIAL


def test_finalise_disposition_is_disconnected_when_nothing_was_answered(
    db_session: Session, seeded_patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    call = _call(db_session, seeded_patient_and_programme)
    record_turn(db_session, call_id=call.id, sequence=1, node_id="greeting")

    assert finalise_disposition(db_session, call).disposition is CallDisposition.DISCONNECTED


def test_finalise_disposition_keeps_one_that_is_already_set(
    db_session: Session, seeded_patient_and_programme: tuple[uuid.UUID, uuid.UUID]
) -> None:
    call = _call(db_session, seeded_patient_and_programme)
    set_disposition(db_session, call, CallDisposition.NO_ANSWER)

    assert finalise_disposition(db_session, call).disposition is CallDisposition.NO_ANSWER


def _open_call(db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID], age_minutes: int):  # type: ignore[no-untyped-def]
    import datetime

    call = db_session.get(CallAttempt, seeded_call[0])
    assert call is not None
    now = datetime.datetime.now(datetime.UTC)
    call.started_at = now - datetime.timedelta(minutes=age_minutes)
    db_session.commit()
    return call, now


def test_close_stale_calls_ends_only_old_open_calls(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    """Safety net: an open call older than the cap is ended as disconnected; one
    that has already ended is not touched again."""
    import datetime

    from voice_runner.persistence import close_stale_calls

    call, now = _open_call(db_session, seeded_call, 11)
    cap = datetime.timedelta(minutes=10)

    assert close_stale_calls(db_session, now=now, max_age=cap) == [call.id]
    db_session.refresh(call)
    assert call.disposition is CallDisposition.DISCONNECTED
    assert call.ended_at is not None
    assert close_stale_calls(db_session, now=now, max_age=cap) == []


def test_close_stale_calls_leaves_a_recent_call_open(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    import datetime

    from voice_runner.persistence import close_stale_calls

    call, now = _open_call(db_session, seeded_call, 9)

    assert close_stale_calls(db_session, now=now, max_age=datetime.timedelta(minutes=10)) == []
    db_session.refresh(call)
    assert call.ended_at is None


def test_close_stale_calls_keeps_a_disposition_the_call_already_has(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    import datetime

    from voice_runner.persistence import close_stale_calls

    call, now = _open_call(db_session, seeded_call, 11)
    call.disposition = CallDisposition.NO_ANSWER
    db_session.commit()

    close_stale_calls(db_session, now=now, max_age=datetime.timedelta(minutes=10))

    db_session.refresh(call)
    assert call.disposition is CallDisposition.NO_ANSWER
    assert call.ended_at is not None


def test_raise_call_alerts_stores_what_the_rules_engine_returns(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    """A dangerous answer on the call becomes an alert on the patient — decided
    by a rule (data), not by anything in voice-runner."""
    from care_api.db.enums import AlertSeverity, RuleScopeKind, SymptomTrend
    from care_api.db.models import Alert
    from care_api.schemas.rules import RuleVersionCreate
    from care_api.services.rules import create_rule_version
    from voice_runner.persistence import raise_call_alerts

    call_id, patient_id = seeded_call
    create_rule_version(
        db_session,
        RuleVersionCreate(
            rule_key="draft-pain-8-or-more",
            scope_kind=RuleScopeKind.PATIENT,
            scope_ref=patient_id,
            condition={
                "kind": "comparison",
                "fact": "symptoms.pain.severity",
                "op": "gte",
                "value": 8,
            },
            severity=AlertSeverity.HIGH,
            sla_minutes=30,
            pathway=["treating_doctor"],
        ),
        actor_user_id=None,
    )
    db_session.commit()
    db_session.add(
        SymptomReport(
            patient_id=patient_id,
            symptom="pain",
            is_configured=True,
            capture=CaptureState.VALUE,
            severity=9,
            trend=SymptomTrend.UNCHANGED,
            reported_on=datetime.date.today(),
            call_id=call_id,
        )
    )
    db_session.commit()

    assert raise_call_alerts(db_session, patient_id=patient_id, call_id=call_id) == 1
    [alert] = db_session.scalars(select(Alert).where(Alert.patient_id == patient_id)).all()
    assert alert.triggered_by_call_id == call_id
    assert alert.severity is AlertSeverity.HIGH
    # Run again (the end-of-call pass): still one alert.
    assert raise_call_alerts(db_session, patient_id=patient_id, call_id=call_id) == 0


def test_raise_call_alerts_never_breaks_the_call_when_evaluation_fails(
    db_session: Session,
    seeded_call: tuple[uuid.UUID, uuid.UUID],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from voice_runner import persistence

    def boom(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("raw patient speech must not be logged")

    monkeypatch.setattr(persistence, "raise_alerts_for_call", boom)
    # alembic's logging setup (used by the DB fixtures) disables existing loggers.
    monkeypatch.setattr(persistence._log, "disabled", False)
    call_id, patient_id = seeded_call

    assert persistence.raise_call_alerts(db_session, patient_id=patient_id, call_id=call_id) == 0
    assert f"call_id={call_id}" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "raw patient speech" not in caplog.text
