"""``--demo``: a throwaway facility + patient + draft programme, so there's
something to call without onboarding a real patient first.

Reuses ``care_api.services.patients.register_patient`` (Phase 1.3) rather than
inserting rows by hand — the same registration path a real onboarding call
would take, minus a real facility (there's no /facilities endpoint; care-api's
own tests seed one directly too).
"""

from __future__ import annotations

import datetime
import uuid

from sqlalchemy.orm import Session

from care_api.db.enums import LanguageCode
from care_api.db.models import Facility
from care_api.schemas.onboarding import PatientOnboardingCreate, PatientOnboardingResult
from care_api.services.patients import register_patient

DEMO_ACTOR_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")


def seed_demo_patient(session: Session, *, language: LanguageCode) -> PatientOnboardingResult:
    facility = Facility(name="voice-runner demo facility")
    session.add(facility)
    session.flush()

    today = datetime.date.today()
    payload = PatientOnboardingCreate(
        facility_id=facility.id,
        full_name="Demo Patient",
        # A fixed number would collide with an earlier demo run's still-active
        # patient (patients_phone_active_idx is a real uniqueness constraint) —
        # each --demo invocation gets its own throwaway number.
        phone_e164=f"+91{uuid.uuid4().int % 900_000_000 + 100_000_000}",
        preferred_language=language,
        starts_on=today,
        ends_on=today + datetime.timedelta(days=30),
    )
    result = register_patient(
        session, payload, actor_user_id=DEMO_ACTOR_ID, actor_facility_id=facility.id
    )
    session.commit()
    return result
