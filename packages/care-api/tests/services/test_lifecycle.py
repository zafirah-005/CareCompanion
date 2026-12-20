"""4.3: programme completion (end date / care-team instruction) and
withdrawal (cascaded from consent withdrawal, see test_consent.py) — both
terminal transitions, same shape as activation, tested the same way as
test_activation.py's ``activate_programme``.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import ProgrammeStatus
from care_api.db.models import AuditLog, CareProgramme
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.services.errors import NotFoundError, ProgrammeNotActiveError
from care_api.services.lifecycle import complete_programme, withdraw_programme


def _activate(db_session: Session, programme_id: uuid.UUID) -> None:
    programme = db_session.get(CareProgramme, programme_id)
    assert programme is not None
    programme.status = ProgrammeStatus.ACTIVE
    db_session.flush()


def test_complete_programme_from_active_sets_status_and_completed_at(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    programme_id = registered_patient.programme.id
    _activate(db_session, programme_id)

    result = complete_programme(db_session, programme_id, actor_user_id=actor_user_id)

    assert result.status is ProgrammeStatus.COMPLETED
    assert result.completed_at is not None
    assert result.withdrawn_at is None

    entry = db_session.execute(
        select(AuditLog).where(
            AuditLog.subject_table == "care_programmes",
            AuditLog.subject_id == programme_id,
            AuditLog.event_type == "care_programme.completed",
        )
    ).scalar_one()
    assert entry.actor_kind == "user"
    assert entry.before_value is not None and entry.before_value["status"] == "active"
    assert entry.after_value is not None and entry.after_value["status"] == "completed"


def test_complete_programme_with_no_actor_is_a_system_event(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    """The end-date sweep (scheduler) has no user click behind it."""
    programme_id = registered_patient.programme.id
    _activate(db_session, programme_id)

    complete_programme(db_session, programme_id, actor_user_id=None)

    entry = db_session.execute(
        select(AuditLog).where(
            AuditLog.subject_table == "care_programmes",
            AuditLog.subject_id == programme_id,
            AuditLog.event_type == "care_programme.completed",
        )
    ).scalar_one()
    assert entry.actor_kind == "system"
    assert entry.actor_id is None


def test_complete_draft_programme_is_rejected(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(ProgrammeNotActiveError):
        complete_programme(db_session, registered_patient.programme.id, actor_user_id=actor_user_id)


def test_complete_already_completed_programme_is_rejected(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    programme_id = registered_patient.programme.id
    _activate(db_session, programme_id)
    complete_programme(db_session, programme_id, actor_user_id=actor_user_id)

    with pytest.raises(ProgrammeNotActiveError):
        complete_programme(db_session, programme_id, actor_user_id=actor_user_id)


def test_complete_programme_for_an_unknown_programme_is_not_found(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(NotFoundError):
        complete_programme(db_session, uuid.uuid4(), actor_user_id=actor_user_id)


def test_withdraw_programme_from_active_sets_status_and_withdrawn_at(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    programme_id = registered_patient.programme.id
    _activate(db_session, programme_id)

    result = withdraw_programme(db_session, programme_id, actor_user_id=actor_user_id)

    assert result.status is ProgrammeStatus.WITHDRAWN
    assert result.withdrawn_at is not None
    assert result.completed_at is None

    entry = db_session.execute(
        select(AuditLog).where(
            AuditLog.subject_table == "care_programmes",
            AuditLog.subject_id == programme_id,
            AuditLog.event_type == "care_programme.withdrawn",
        )
    ).scalar_one()
    assert entry.after_value is not None and entry.after_value["status"] == "withdrawn"


def test_withdraw_draft_programme_is_rejected(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(ProgrammeNotActiveError):
        withdraw_programme(db_session, registered_patient.programme.id, actor_user_id=actor_user_id)
