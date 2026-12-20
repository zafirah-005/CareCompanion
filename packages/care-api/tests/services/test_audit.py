"""4.3 hardening: the audit trail must be able to reconstruct a patient's
complete interaction history for any period — this is the read side of
GV-03..05's "every state-changing call writes exactly one audit_log row."
"""

from __future__ import annotations

import datetime
import uuid

from sqlalchemy.orm import Session

from care_api.db.models import AuditLog, Patient
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.services.audit import reconstruct_patient_history

_DAY1 = datetime.datetime(2026, 9, 1, 9, 0, tzinfo=datetime.UTC)
_DAY2 = datetime.datetime(2026, 9, 2, 9, 0, tzinfo=datetime.UTC)
_DAY3 = datetime.datetime(2026, 9, 3, 9, 0, tzinfo=datetime.UTC)
_DAY5 = datetime.datetime(2026, 9, 5, 9, 0, tzinfo=datetime.UTC)


def _write(
    db_session: Session, *, patient_id: uuid.UUID, event_type: str, occurred_at: datetime.datetime
) -> None:
    entry = AuditLog(
        occurred_at=occurred_at,
        actor_kind="system",
        actor_id=None,
        patient_id=patient_id,
        event_type=event_type,
        subject_table="test_fixture",
        subject_id=uuid.uuid4(),
    )
    db_session.add(entry)
    db_session.flush()


def test_reconstruction_returns_one_patients_events_in_chronological_order(
    db_session: Session, registered_patient: PatientOnboardingResult, facility_id: uuid.UUID
) -> None:
    patient_id = registered_patient.patient.id
    other_patient = Patient(
        facility_id=facility_id,
        full_name="Other Patient",
        phone_e164="+919812399999",
        preferred_language="en",
    )
    db_session.add(other_patient)
    db_session.flush()

    # Several different domains, deliberately written out of chronological
    # order to prove reconstruction sorts by occurred_at, not insertion order.
    _write(db_session, patient_id=patient_id, event_type="consent.granted", occurred_at=_DAY2)
    _write(
        db_session, patient_id=patient_id, event_type="care_programme.activated", occurred_at=_DAY1
    )
    _write(db_session, patient_id=patient_id, event_type="alert.created", occurred_at=_DAY3)
    # Out of the requested window entirely.
    _write(db_session, patient_id=patient_id, event_type="notification.sent", occurred_at=_DAY5)
    # A different patient's event, same window — must never leak in.
    _write(db_session, patient_id=other_patient.id, event_type="consent.granted", occurred_at=_DAY2)

    history = reconstruct_patient_history(db_session, patient_id=patient_id, start=_DAY1, end=_DAY3)

    assert [h.event_type for h in history] == [
        "care_programme.activated",
        "consent.granted",
        "alert.created",
    ]
    assert all(h.patient_id == patient_id for h in history)


def test_reconstruction_for_a_patient_with_no_events_is_empty(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    history = reconstruct_patient_history(
        db_session, patient_id=registered_patient.patient.id, start=_DAY1, end=_DAY5
    )
    assert history == []


def test_reconstruction_window_boundaries_are_inclusive(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    patient_id = registered_patient.patient.id
    _write(db_session, patient_id=patient_id, event_type="consent.granted", occurred_at=_DAY1)
    _write(db_session, patient_id=patient_id, event_type="consent.withdrawn", occurred_at=_DAY3)

    history = reconstruct_patient_history(db_session, patient_id=patient_id, start=_DAY1, end=_DAY3)

    assert [h.event_type for h in history] == ["consent.granted", "consent.withdrawn"]
