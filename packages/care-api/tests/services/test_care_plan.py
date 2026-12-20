"""ON-02: care-plan capture — medications, diet/hydration/activity/physiotherapy,
vitals to monitor, appointments — and which components are activated.
"""

from __future__ import annotations

import datetime
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import AppointmentState
from care_api.db.models import AuditLog, MedicationSchedule
from care_api.schemas.care_plan import (
    AppointmentCreate,
    CareActivityCreate,
    MedicationCreate,
    MedicationScheduleCreate,
    VitalsConfigCreate,
)
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.services.care_plan import (
    add_appointment,
    add_care_activity,
    add_medication,
    add_medication_schedule,
    add_vitals_config,
    set_activated_components,
)
from care_api.services.errors import ConflictError, NotFoundError, UnknownCarePlanComponentError


def test_add_medication_captures_name_and_spoken_forms_on02(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    medication = add_medication(
        db_session,
        MedicationCreate(
            programme_id=registered_patient.programme.id,
            name="Metoprolol",
            spoken_names={"mr": "metoprolol", "hi": "metoprolol"},
            form="tablet",
        ),
        actor_user_id=actor_user_id,
    )
    assert medication.name == "Metoprolol"
    assert medication.spoken_names == {"mr": "metoprolol", "hi": "metoprolol"}


def test_add_medication_schedule_is_effective_dated_md09(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    medication = add_medication(
        db_session,
        MedicationCreate(programme_id=registered_patient.programme.id, name="Aspirin"),
        actor_user_id=actor_user_id,
    )
    schedule = add_medication_schedule(
        db_session,
        medication.id,
        MedicationScheduleCreate(
            medication_id=medication.id,
            quantity="1 tablet",
            times_of_day=[datetime.time(8, 0)],
            effective_from=datetime.date(2026, 9, 1),
        ),
        actor_user_id=actor_user_id,
    )
    assert schedule.quantity == "1 tablet"
    assert schedule.effective_to is None  # current


def test_add_medication_schedule_supersedes_the_prior_current_schedule_md09(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    medication = add_medication(
        db_session,
        MedicationCreate(programme_id=registered_patient.programme.id, name="Metformin"),
        actor_user_id=actor_user_id,
    )
    schedule_a = add_medication_schedule(
        db_session,
        medication.id,
        MedicationScheduleCreate(
            medication_id=medication.id,
            quantity="500 mg",
            times_of_day=[datetime.time(8, 0)],
            effective_from=datetime.date(2026, 9, 1),
        ),
        actor_user_id=actor_user_id,
    )
    assert schedule_a.effective_to is None

    schedule_b = add_medication_schedule(
        db_session,
        medication.id,
        MedicationScheduleCreate(
            medication_id=medication.id,
            quantity="1000 mg",
            times_of_day=[datetime.time(8, 0)],
            effective_from=datetime.date(2026, 9, 15),
        ),
        actor_user_id=actor_user_id,
    )

    refreshed_a = db_session.get(MedicationSchedule, schedule_a.id)
    assert refreshed_a is not None
    assert refreshed_a.effective_to == datetime.date(2026, 9, 15)
    assert schedule_b.effective_to is None

    entry = db_session.execute(
        select(AuditLog).where(
            AuditLog.subject_table == "medication_schedules",
            AuditLog.subject_id == schedule_a.id,
            AuditLog.event_type == "medication_schedule.superseded",
        )
    ).scalar_one()
    assert entry.before_value is not None
    assert entry.before_value["effective_to"] is None
    assert entry.after_value is not None
    assert entry.after_value["effective_to"] == "2026-09-15"


def test_add_medication_schedule_rejects_an_effective_from_before_the_current_schedule_md09(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    medication = add_medication(
        db_session,
        MedicationCreate(programme_id=registered_patient.programme.id, name="Metformin"),
        actor_user_id=actor_user_id,
    )
    add_medication_schedule(
        db_session,
        medication.id,
        MedicationScheduleCreate(
            medication_id=medication.id,
            quantity="500 mg",
            times_of_day=[datetime.time(8, 0)],
            effective_from=datetime.date(2026, 9, 15),
        ),
        actor_user_id=actor_user_id,
    )

    with pytest.raises(ConflictError):
        add_medication_schedule(
            db_session,
            medication.id,
            MedicationScheduleCreate(
                medication_id=medication.id,
                quantity="1000 mg",
                times_of_day=[datetime.time(8, 0)],
                effective_from=datetime.date(2026, 9, 1),
            ),
            actor_user_id=actor_user_id,
        )


def test_add_care_activity_accepts_the_schema_vocabulary_on02(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    # "diet" from the onboarding prompt maps to kind="meal" (db/schema.sql's vocabulary).
    activity = add_care_activity(
        db_session,
        CareActivityCreate(
            programme_id=registered_patient.programme.id,
            kind="meal",
            target={"calories": 1800, "restrictions": ["low_salt"]},
        ),
        actor_user_id=actor_user_id,
    )
    assert activity.kind == "meal"
    assert activity.target["calories"] == 1800


def test_add_care_activity_rejects_an_unknown_kind_on02(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(UnknownCarePlanComponentError):
        add_care_activity(
            db_session,
            CareActivityCreate(
                programme_id=registered_patient.programme.id, kind="diet", target={}
            ),
            actor_user_id=actor_user_id,
        )


def test_add_vitals_config_captures_plausible_bounds_on02(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    config = add_vitals_config(
        db_session,
        VitalsConfigCreate(
            programme_id=registered_patient.programme.id,
            vital="spo2",
            unit="%",
            plausible_min=90,
            plausible_max=100,
        ),
        actor_user_id=actor_user_id,
    )
    assert config.vital == "spo2"
    assert config.plausible_min == 90


def test_add_appointment_captures_location_and_preparation_on02(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    appointment = add_appointment(
        db_session,
        AppointmentCreate(
            programme_id=registered_patient.programme.id,
            kind="follow_up",
            scheduled_for=datetime.datetime(2026, 9, 20, 10, 0, tzinfo=datetime.UTC),
            location="OPD 3",
            preparation="bring discharge summary",
        ),
        actor_user_id=actor_user_id,
    )
    assert appointment.location == "OPD 3"
    assert appointment.state is AppointmentState.SCHEDULED


def test_set_activated_components_records_before_and_after_gv04(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    pid = registered_patient.programme.id
    programme = set_activated_components(
        db_session, pid, ["medication", "vitals"], actor_user_id=actor_user_id
    )
    assert programme.activated_components == ["medication", "vitals"]

    entry = db_session.execute(
        select(AuditLog).where(
            AuditLog.subject_table == "care_programmes",
            AuditLog.subject_id == pid,
            AuditLog.event_type == "care_programme.activated_components_set",
        )
    ).scalar_one()
    assert entry.before_value is not None
    assert entry.before_value["activated_components"] == []
    assert entry.after_value is not None
    assert entry.after_value["activated_components"] == ["medication", "vitals"]


def test_set_activated_components_rejects_an_unknown_component_on02(
    db_session: Session, registered_patient: PatientOnboardingResult, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(UnknownCarePlanComponentError):
        set_activated_components(
            db_session,
            registered_patient.programme.id,
            ["medication", "sleep_hygiene"],
            actor_user_id=actor_user_id,
        )


def test_set_activated_components_for_an_unknown_programme_is_not_found(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(NotFoundError):
        set_activated_components(db_session, uuid.uuid4(), ["vitals"], actor_user_id=actor_user_id)


def test_add_medication_for_an_unknown_programme_is_not_found(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(NotFoundError):
        add_medication(
            db_session,
            MedicationCreate(programme_id=uuid.uuid4(), name="Aspirin"),
            actor_user_id=actor_user_id,
        )


def test_add_medication_schedule_for_an_unknown_medication_is_not_found(
    db_session: Session, actor_user_id: uuid.UUID
) -> None:
    with pytest.raises(NotFoundError):
        add_medication_schedule(
            db_session,
            uuid.uuid4(),
            MedicationScheduleCreate(
                medication_id=uuid.uuid4(),
                quantity="1 tablet",
                times_of_day=[datetime.time(8, 0)],
                effective_from=datetime.date(2026, 9, 1),
            ),
            actor_user_id=actor_user_id,
        )
