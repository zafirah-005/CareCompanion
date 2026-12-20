"""PR-01: the caregiver daily summary — deterministic formatting of facts
already recorded elsewhere, filtered to only the information categories a
caregiver is actually authorised for (GV-02). Same footing as
``templates.py``'s alert body: no clinical judgement is made or implied here,
just a report of what already happened. Never goes through the patient-facing
content library (CLAUDE.md's requirement there governs what a *patient*
hears on a call, not a caregiver SMS — same distinction ``templates.py``
already draws).
"""

from __future__ import annotations

import datetime
import uuid
import zoneinfo
from collections.abc import Collection, Mapping
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import CaptureState
from care_api.db.models import SymptomReport, VitalReading
from care_api.services.adherence import adherence_for_day
from care_api.services.appointments import list_upcoming_appointments

#: The daily-summary information categories — deliberately excludes "alerts"
#: (docs/prompts.md §4.2's daily summary is routine progress, not a clinical
#: alert; that stays on notifier.routing's existing `_ALERTS_CATEGORY`
#: pathway). Reuses the same provisional vocabulary as
#: `dashboard/src/onboarding/constants.ts::CAREGIVER_CATEGORIES`.
CATEGORIES: tuple[str, ...] = ("medication", "vitals", "symptoms", "appointments")

_IST = zoneinfo.ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True)
class MedicationSummaryFacts:
    scheduled: int
    taken: int


@dataclass(frozen=True)
class VitalSummaryFacts:
    vital: str
    #: None means captured as REFUSED or NOT_CAPTURED that day — a missing
    #: vital is never reported as a value (CLAUDE.md).
    latest_value: float | None


@dataclass(frozen=True)
class SymptomSummaryFacts:
    symptom: str
    trend: str


@dataclass(frozen=True)
class AppointmentSummaryFacts:
    kind: str
    scheduled_for_iso: str


@dataclass(frozen=True)
class DailySummaryFacts:
    #: None when nothing was scheduled that day — never a fabricated 0/2.
    medication: MedicationSummaryFacts | None
    vitals: tuple[VitalSummaryFacts, ...]
    symptoms: tuple[SymptomSummaryFacts, ...]
    next_appointment: AppointmentSummaryFacts | None


def gather_daily_summary_facts(
    session: Session, patient_id: uuid.UUID, day: datetime.date, *, now: datetime.datetime
) -> DailySummaryFacts:
    adherence = adherence_for_day(session, patient_id, day)
    medication = (
        MedicationSummaryFacts(scheduled=adherence.scheduled, taken=adherence.taken)
        if adherence.scheduled > 0
        else None
    )
    return DailySummaryFacts(
        medication=medication,
        vitals=_vitals_for_day(session, patient_id, day),
        symptoms=_symptoms_for_day(session, patient_id, day),
        next_appointment=_next_appointment(session, patient_id, now=now),
    )


def _vitals_for_day(
    session: Session, patient_id: uuid.UUID, day: datetime.date
) -> tuple[VitalSummaryFacts, ...]:
    start = datetime.datetime.combine(day, datetime.time.min, tzinfo=_IST)
    end = start + datetime.timedelta(days=1)
    readings = (
        session.execute(
            select(VitalReading)
            .where(
                VitalReading.patient_id == patient_id,
                VitalReading.reported_at >= start,
                VitalReading.reported_at < end,
            )
            .order_by(VitalReading.vital, VitalReading.reported_at.desc())
        )
        .scalars()
        .all()
    )
    latest_by_vital: dict[str, VitalReading] = {}
    for reading in readings:
        latest_by_vital.setdefault(reading.vital, reading)
    return tuple(
        VitalSummaryFacts(
            vital=vital,
            latest_value=float(reading.value)
            if reading.capture is CaptureState.VALUE and reading.value is not None
            else None,
        )
        for vital, reading in latest_by_vital.items()
    )


def _symptoms_for_day(
    session: Session, patient_id: uuid.UUID, day: datetime.date
) -> tuple[SymptomSummaryFacts, ...]:
    reports = (
        session.execute(
            select(SymptomReport).where(
                SymptomReport.patient_id == patient_id, SymptomReport.reported_on == day
            )
        )
        .scalars()
        .all()
    )
    return tuple(SymptomSummaryFacts(symptom=r.symptom, trend=r.trend.value) for r in reports)


def _next_appointment(
    session: Session, patient_id: uuid.UUID, *, now: datetime.datetime
) -> AppointmentSummaryFacts | None:
    upcoming = list_upcoming_appointments(session, patient_id, now=now)
    if not upcoming:
        return None
    appointment = upcoming[0]
    return AppointmentSummaryFacts(
        kind=appointment.kind, scheduled_for_iso=appointment.scheduled_for.isoformat()
    )


def build_daily_summary_sections(
    facts: DailySummaryFacts, authorised_categories: Collection[str]
) -> dict[str, str]:
    """One line per authorised category that actually has something to
    report — never a category the caregiver isn't authorised for (GV-02),
    and never a line for a category with nothing captured that day."""
    sections: dict[str, str] = {}
    if "medication" in authorised_categories and facts.medication is not None:
        m = facts.medication
        sections["medication"] = f"Medication: took {m.taken} of {m.scheduled} doses today."
    if "vitals" in authorised_categories and facts.vitals:
        parts = [
            f"{v.vital} {v.latest_value}"
            if v.latest_value is not None
            else f"{v.vital} not recorded"
            for v in facts.vitals
        ]
        sections["vitals"] = "Vitals: " + ", ".join(parts) + "."
    if "symptoms" in authorised_categories and facts.symptoms:
        parts = [f"{s.symptom} ({s.trend})" for s in facts.symptoms]
        sections["symptoms"] = "Symptoms: " + ", ".join(parts) + "."
    if "appointments" in authorised_categories and facts.next_appointment is not None:
        a = facts.next_appointment
        sections["appointments"] = f"Next appointment: {a.kind} on {a.scheduled_for_iso}."
    return sections


def render_daily_summary_body(*, patient_name: str, sections: Mapping[str, str]) -> str:
    if not sections:
        return f"Daily update for {patient_name}: nothing new to report today."
    ordered = " ".join(sections[c] for c in CATEGORIES if c in sections)
    return f"Daily update for {patient_name}: {ordered}"
