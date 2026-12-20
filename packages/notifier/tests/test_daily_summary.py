"""PR-01: the caregiver daily summary — pure formatting tests for
``build_daily_summary_sections``/``render_daily_summary_body``, plus a
DB-backed test for ``gather_daily_summary_facts``.
"""

from __future__ import annotations

import datetime

from sqlalchemy.orm import Session

from care_api.db.enums import CaptureState, DoseState
from care_api.db.models import (
    Appointment,
    DoseEvent,
    Medication,
    MedicationSchedule,
    SymptomReport,
    VitalReading,
)
from care_api.schemas.onboarding import PatientOnboardingResult
from notifier.daily_summary import (
    AppointmentSummaryFacts,
    DailySummaryFacts,
    MedicationSummaryFacts,
    SymptomSummaryFacts,
    VitalSummaryFacts,
    build_daily_summary_sections,
    gather_daily_summary_facts,
    render_daily_summary_body,
)

_FULL_FACTS = DailySummaryFacts(
    medication=MedicationSummaryFacts(scheduled=2, taken=1),
    vitals=(VitalSummaryFacts(vital="spo2", latest_value=96.0),),
    symptoms=(SymptomSummaryFacts(symptom="breathlessness", trend="worsened"),),
    next_appointment=AppointmentSummaryFacts(
        kind="doctor", scheduled_for_iso="2026-09-20T10:00:00"
    ),
)


def test_sections_only_include_authorised_categories() -> None:
    sections = build_daily_summary_sections(_FULL_FACTS, authorised_categories={"medication"})
    assert set(sections) == {"medication"}
    assert sections["medication"] == "Medication: took 1 of 2 doses today."


def test_sections_include_every_authorised_category_with_data() -> None:
    sections = build_daily_summary_sections(
        _FULL_FACTS, authorised_categories={"medication", "vitals", "symptoms", "appointments"}
    )
    assert set(sections) == {"medication", "vitals", "symptoms", "appointments"}
    assert sections["vitals"] == "Vitals: spo2 96.0."
    assert sections["symptoms"] == "Symptoms: breathlessness (worsened)."
    assert sections["appointments"] == "Next appointment: doctor on 2026-09-20T10:00:00."


def test_authorised_category_with_no_data_produces_no_section() -> None:
    empty = DailySummaryFacts(medication=None, vitals=(), symptoms=(), next_appointment=None)
    sections = build_daily_summary_sections(
        empty, authorised_categories={"medication", "vitals", "symptoms", "appointments"}
    )
    assert sections == {}


def test_missing_vital_value_is_reported_as_not_recorded_not_zero() -> None:
    facts = DailySummaryFacts(
        medication=None,
        vitals=(VitalSummaryFacts(vital="glucose", latest_value=None),),
        symptoms=(),
        next_appointment=None,
    )
    sections = build_daily_summary_sections(facts, authorised_categories={"vitals"})
    assert sections["vitals"] == "Vitals: glucose not recorded."


def test_render_body_with_no_sections() -> None:
    body = render_daily_summary_body(patient_name="Asha Patil", sections={})
    assert body == "Daily update for Asha Patil: nothing new to report today."


def test_render_body_orders_sections_by_category_not_dict_insertion_order() -> None:
    sections = {
        "appointments": "Next appointment: doctor on X.",
        "medication": "Medication: took 1 of 2 doses today.",
    }
    body = render_daily_summary_body(patient_name="Asha Patil", sections=sections)
    assert body == (
        "Daily update for Asha Patil: Medication: took 1 of 2 doses today. "
        "Next appointment: doctor on X."
    )


def test_gather_facts_reads_medication_vitals_symptoms_and_next_appointment(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    patient_id = registered_patient.patient.id
    programme_id = registered_patient.programme.id
    day = datetime.date(2026, 9, 10)
    now = datetime.datetime(2026, 9, 10, 12, tzinfo=datetime.UTC)

    medication = Medication(programme_id=programme_id, name="Metformin")
    db_session.add(medication)
    db_session.flush()
    schedule = MedicationSchedule(
        medication_id=medication.id,
        quantity="1 tablet",
        times_of_day=[datetime.time(8, 0)],
        effective_from=day,
    )
    db_session.add(schedule)
    db_session.flush()
    db_session.add(
        DoseEvent(
            patient_id=patient_id,
            schedule_id=schedule.id,
            scheduled_for=datetime.datetime(2026, 9, 10, 8, tzinfo=datetime.UTC),
            state=DoseState.TAKEN,
        )
    )
    db_session.add(
        VitalReading(
            patient_id=patient_id,
            vital="spo2",
            capture=CaptureState.VALUE,
            value=95,
            reported_at=datetime.datetime(2026, 9, 10, 9, tzinfo=datetime.UTC),
        )
    )
    db_session.add(
        SymptomReport(
            patient_id=patient_id,
            symptom="breathlessness",
            is_configured=True,
            capture=CaptureState.VALUE,
            severity=6,
            reported_on=day,
        )
    )
    db_session.add(
        Appointment(
            programme_id=programme_id,
            kind="doctor",
            scheduled_for=now + datetime.timedelta(days=3),
        )
    )
    db_session.flush()

    facts = gather_daily_summary_facts(db_session, patient_id, day, now=now)

    assert facts.medication == MedicationSummaryFacts(scheduled=1, taken=1)
    assert facts.vitals == (VitalSummaryFacts(vital="spo2", latest_value=95.0),)
    assert facts.symptoms == (SymptomSummaryFacts(symptom="breathlessness", trend="unknown"),)
    assert facts.next_appointment is not None
    assert facts.next_appointment.kind == "doctor"


def test_gather_facts_reports_no_medication_when_nothing_scheduled(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    facts = gather_daily_summary_facts(
        db_session,
        registered_patient.patient.id,
        datetime.date(2026, 9, 10),
        now=datetime.datetime(2026, 9, 10, 12, tzinfo=datetime.UTC),
    )
    assert facts.medication is None
    assert facts.vitals == ()
    assert facts.symptoms == ()
    assert facts.next_appointment is None
