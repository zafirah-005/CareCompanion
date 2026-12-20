"""DB-05: row-level security enforces facility isolation at the database
layer itself — migration 0005 is what's under test here, not any service
function. Seeding happens via the OWNER connection (bypasses RLS by default,
same pattern as ``tests/conftest.py``'s ``seed_patient``); the assertions run
as the *application* role (``db_session``, care_app) with an explicit
``set_config`` call, exactly like ``api/deps.py::get_actor_context`` does for
a real request.
"""

from __future__ import annotations

import uuid

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from care_api.db.models import Appointment, CareProgramme, Consent, Patient


def _seed_facility_with_patient(
    migrated_db: str, *, facility_name: str, phone_suffix: str
) -> dict[str, uuid.UUID]:
    """One facility, one patient, one consent (one-hop) and one
    programme+appointment (two-hop), inserted as the owner role."""
    engine = create_engine(migrated_db)
    try:
        with engine.begin() as conn:
            facility_id = conn.execute(
                text("INSERT INTO facilities (name) VALUES (:n) RETURNING id"),
                {"n": facility_name},
            ).scalar_one()
            patient_id = conn.execute(
                text(
                    "INSERT INTO patients (facility_id, full_name, phone_e164, preferred_language) "
                    "VALUES (:f, 'Test Patient', :p, 'mr') RETURNING id"
                ),
                {"f": facility_id, "p": f"+9190000{phone_suffix}"},
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO consents "
                    "(patient_id, purpose, state, notice_version, notice_language) "
                    "VALUES (:p, 'voice_contact', 'granted', 'v1', 'mr')"
                ),
                {"p": patient_id},
            )
            programme_id = conn.execute(
                text(
                    "INSERT INTO care_programmes (patient_id, starts_on, ends_on) "
                    "VALUES (:p, '2026-09-01', '2026-10-01') RETURNING id"
                ),
                {"p": patient_id},
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO appointments (programme_id, kind, scheduled_for) "
                    "VALUES (:g, 'follow_up', '2026-09-15T10:00+00')"
                ),
                {"g": programme_id},
            )
    finally:
        engine.dispose()
    return {"facility_id": facility_id, "patient_id": patient_id}


def _set_facility(db_session: Session, facility_id: uuid.UUID) -> None:
    db_session.execute(
        text("SELECT set_config('app.current_facility_id', :fid, true)"),
        {"fid": str(facility_id)},
    )


def test_patients_are_scoped_to_the_current_facility(migrated_db: str, db_session: Session) -> None:
    facility_a = _seed_facility_with_patient(
        migrated_db, facility_name="Facility A", phone_suffix="00001"
    )
    _seed_facility_with_patient(migrated_db, facility_name="Facility B", phone_suffix="00002")

    _set_facility(db_session, facility_a["facility_id"])

    visible = db_session.execute(select(Patient)).scalars().all()

    assert [p.id for p in visible] == [facility_a["patient_id"]]


def test_one_hop_table_consents_is_scoped_via_patient_id(
    migrated_db: str, db_session: Session
) -> None:
    facility_a = _seed_facility_with_patient(
        migrated_db, facility_name="Facility A", phone_suffix="00003"
    )
    _seed_facility_with_patient(migrated_db, facility_name="Facility B", phone_suffix="00004")

    _set_facility(db_session, facility_a["facility_id"])

    visible = db_session.execute(select(Consent)).scalars().all()

    assert len(visible) == 1
    assert visible[0].patient_id == facility_a["patient_id"]


def test_two_hop_table_appointments_is_scoped_via_care_programmes(
    migrated_db: str, db_session: Session
) -> None:
    facility_a = _seed_facility_with_patient(
        migrated_db, facility_name="Facility A", phone_suffix="00005"
    )
    _seed_facility_with_patient(migrated_db, facility_name="Facility B", phone_suffix="00006")

    _set_facility(db_session, facility_a["facility_id"])

    visible = db_session.execute(select(Appointment)).scalars().all()

    assert len(visible) == 1
    programme = db_session.get(CareProgramme, visible[0].programme_id)
    assert programme is not None
    assert programme.patient_id == facility_a["patient_id"]


def test_patients_are_hidden_when_facility_context_is_never_set(
    migrated_db: str, db_session: Session
) -> None:
    """Fails closed: a session that never calls set_config (e.g. a bug that
    skips ``get_actor_context``) must see nothing, not everything."""
    _seed_facility_with_patient(migrated_db, facility_name="Facility A", phone_suffix="00007")

    visible = db_session.execute(select(Patient)).scalars().all()

    assert visible == []


def test_care_system_role_bypasses_rls_across_facilities(
    migrated_db: str, system_db_session: Session
) -> None:
    """The other half of the coverage above: `care_system` (scheduler,
    voice-runner — see migration 0005's docstring) is a legitimately
    cross-facility role and must see every facility's patients even with NO
    set_config call at all, unlike `care_app`."""
    facility_a = _seed_facility_with_patient(
        migrated_db, facility_name="Facility A", phone_suffix="00008"
    )
    facility_b = _seed_facility_with_patient(
        migrated_db, facility_name="Facility B", phone_suffix="00009"
    )

    visible = system_db_session.execute(select(Patient)).scalars().all()

    assert {p.id for p in visible} == {facility_a["patient_id"], facility_b["patient_id"]}
