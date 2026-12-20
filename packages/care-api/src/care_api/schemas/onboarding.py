"""Onboarding schemas: facility, care-team user, patient, caregiver (ON-01..03)."""

from __future__ import annotations

import datetime
import uuid

from pydantic import Field, field_validator

from care_api.db.enums import LanguageCode
from care_api.schemas.care_plan import CareProgrammeRead
from care_api.schemas.common import InputModel, ORMModel, validate_e164

# --------------------------------------------------------------------------- #
# Facility
# --------------------------------------------------------------------------- #


class FacilityCreate(InputModel):
    name: str


class FacilityRead(ORMModel):
    id: uuid.UUID
    name: str
    created_at: datetime.datetime


# --------------------------------------------------------------------------- #
# Care-team user
# --------------------------------------------------------------------------- #


class UserCreate(InputModel):
    facility_id: uuid.UUID
    full_name: str
    role: str  # clinician | nurse | care_coordinator | admin
    email: str | None = None
    is_active: bool = True


class UserRead(ORMModel):
    id: uuid.UUID
    facility_id: uuid.UUID
    full_name: str
    role: str
    email: str | None
    is_active: bool
    created_at: datetime.datetime


# --------------------------------------------------------------------------- #
# Patient
# --------------------------------------------------------------------------- #


class PatientCreate(InputModel):
    facility_id: uuid.UUID
    full_name: str
    phone_e164: str
    preferred_language: LanguageCode
    date_of_birth: datetime.date | None = None
    diagnosis: str | None = None
    discharged_on: datetime.date | None = None
    treating_user_id: uuid.UUID | None = None

    _validate_phone = field_validator("phone_e164")(validate_e164)


class PatientRead(ORMModel):
    id: uuid.UUID
    facility_id: uuid.UUID
    full_name: str
    phone_e164: str
    preferred_language: LanguageCode
    date_of_birth: datetime.date | None
    diagnosis: str | None
    discharged_on: datetime.date | None
    treating_user_id: uuid.UUID | None
    created_at: datetime.datetime


# --------------------------------------------------------------------------- #
# ON-01: patient registration bundles demographics/contact/diagnosis/language
# with programme duration — one onboarding step creates the Patient AND a draft
# CareProgramme.
# --------------------------------------------------------------------------- #


class PatientOnboardingCreate(InputModel):
    facility_id: uuid.UUID
    full_name: str
    phone_e164: str
    preferred_language: LanguageCode
    starts_on: datetime.date
    ends_on: datetime.date
    date_of_birth: datetime.date | None = None
    diagnosis: str | None = None
    discharged_on: datetime.date | None = None
    treating_user_id: uuid.UUID | None = None

    _validate_phone = field_validator("phone_e164")(validate_e164)


class PatientOnboardingResult(ORMModel):
    """Not built from an ORM row — a composite of the two rows just created."""

    patient: PatientRead
    programme: CareProgrammeRead


# --------------------------------------------------------------------------- #
# Caregiver
# --------------------------------------------------------------------------- #


class CaregiverCreate(InputModel):
    patient_id: uuid.UUID
    full_name: str
    relationship: str
    phone_e164: str
    preferred_language: LanguageCode | None = None
    # GV-02: what this individual may receive — never assume "all".
    authorised_categories: list[str] = Field(default_factory=list)
    is_primary: bool = False

    _validate_phone = field_validator("phone_e164")(validate_e164)


class CaregiverRead(ORMModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    full_name: str
    relationship: str
    phone_e164: str
    preferred_language: LanguageCode | None
    authorised_categories: list[str]
    is_primary: bool
    created_at: datetime.datetime
