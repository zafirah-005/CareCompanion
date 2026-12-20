"""Care-plan capture schemas: programme, medications and schedules, activities,
vitals config, symptoms config, appointments (ON-05, MD-*, LS-*, VT-*, AP-*).

JSONB config blobs are typed ``dict[str, object]`` for now; each is tightened to a
component-specific model in the phase that implements that component.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

from pydantic import Field

from care_api.db.enums import AppointmentState, ProgrammeStatus
from care_api.schemas.common import InputModel, ORMModel

# --------------------------------------------------------------------------- #
# Programme
# --------------------------------------------------------------------------- #


class CareProgrammeCreate(InputModel):
    patient_id: uuid.UUID
    starts_on: datetime.date
    ends_on: datetime.date
    status: ProgrammeStatus = ProgrammeStatus.DRAFT
    call_config: dict[str, object] = Field(default_factory=dict)
    activated_components: list[str] = Field(default_factory=list)
    progress_weights: dict[str, object] = Field(default_factory=dict)
    activated_at: datetime.datetime | None = None
    completed_at: datetime.datetime | None = None


class CareProgrammeRead(ORMModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    status: ProgrammeStatus
    starts_on: datetime.date
    ends_on: datetime.date
    call_config: dict[str, object]
    activated_components: list[str]
    progress_weights: dict[str, object]
    activated_at: datetime.datetime | None
    completed_at: datetime.datetime | None
    withdrawn_at: datetime.datetime | None
    created_at: datetime.datetime


# --------------------------------------------------------------------------- #
# Medication + effective-dated schedule (MD-09)
# --------------------------------------------------------------------------- #


class MedicationCreate(InputModel):
    programme_id: uuid.UUID
    name: str  # as prescribed, English
    spoken_names: dict[str, object] = Field(default_factory=dict)
    form: str | None = None


class MedicationRead(ORMModel):
    id: uuid.UUID
    programme_id: uuid.UUID
    name: str
    spoken_names: dict[str, object]
    form: str | None
    created_at: datetime.datetime


class MedicationScheduleCreate(InputModel):
    medication_id: uuid.UUID
    quantity: str  # "1 tablet", "5 ml" — as prescribed, never computed
    times_of_day: list[datetime.time]
    effective_from: datetime.date
    deferral_window_minutes: int = 60
    max_deferrals: int = 2
    effective_to: datetime.date | None = None  # null = current


class MedicationScheduleRead(ORMModel):
    id: uuid.UUID
    medication_id: uuid.UUID
    quantity: str
    times_of_day: list[datetime.time]
    deferral_window_minutes: int
    max_deferrals: int
    effective_from: datetime.date
    effective_to: datetime.date | None
    created_at: datetime.datetime


# --------------------------------------------------------------------------- #
# Lifestyle activities (LS-01..05)
# --------------------------------------------------------------------------- #


class CareActivityCreate(InputModel):
    programme_id: uuid.UUID
    kind: str  # meal | hydration | activity | physiotherapy
    target: dict[str, object]  # shape depends on kind
    times_of_day: list[datetime.time] = Field(default_factory=list)


class CareActivityRead(ORMModel):
    id: uuid.UUID
    programme_id: uuid.UUID
    kind: str
    target: dict[str, object]
    times_of_day: list[datetime.time]
    created_at: datetime.datetime


# --------------------------------------------------------------------------- #
# Vitals config (VT-02, VT-03)
# --------------------------------------------------------------------------- #


class VitalsConfigCreate(InputModel):
    programme_id: uuid.UUID
    vital: str  # bp_systolic | glucose | spo2 | temperature | pulse | weight | ...
    unit: str
    plausible_min: Decimal
    plausible_max: Decimal
    set_by_user_id: uuid.UUID | None = None


class VitalsConfigRead(ORMModel):
    id: uuid.UUID
    programme_id: uuid.UUID
    vital: str
    unit: str
    plausible_min: Decimal
    plausible_max: Decimal
    set_by_user_id: uuid.UUID | None
    created_at: datetime.datetime


# --------------------------------------------------------------------------- #
# Symptoms config (CI-01)
# --------------------------------------------------------------------------- #


class SymptomsConfigCreate(InputModel):
    programme_id: uuid.UUID
    symptom: str
    scale: str  # the approved severity scale id, from the content library
    ask_order: int


class SymptomsConfigRead(ORMModel):
    id: uuid.UUID
    programme_id: uuid.UUID
    symptom: str
    scale: str
    ask_order: int
    created_at: datetime.datetime


# --------------------------------------------------------------------------- #
# Appointments (AP-01)
# --------------------------------------------------------------------------- #


class AppointmentCreate(InputModel):
    programme_id: uuid.UUID
    kind: str  # doctor | lab | therapy | follow_up
    scheduled_for: datetime.datetime
    location: str | None = None
    preparation: str | None = None  # fasting, bring reports, etc.
    lead_time_hours: int = 24
    state: AppointmentState = AppointmentState.SCHEDULED


class AppointmentRead(ORMModel):
    id: uuid.UUID
    programme_id: uuid.UUID
    kind: str
    scheduled_for: datetime.datetime
    location: str | None
    preparation: str | None
    lead_time_hours: int
    state: AppointmentState
    created_at: datetime.datetime
