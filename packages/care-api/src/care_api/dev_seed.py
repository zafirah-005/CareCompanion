"""Dev-only demo seed: one facility, one clinician, one callable demo patient.

Run (development only)::

    uv run python -m care_api.dev_seed

It creates, through the same audited service functions the API uses:

* a "Demo Clinic" facility;
* a clinician with the fixed id ``DEMO_CLINICIAN_ID``. That is the id the dashboard
  sends in ``X-Acting-User-Id`` before anyone picks a user
  (``dashboard/src/api/http.ts``), so the Patients tab works without clicking;
* the DRAFT red-flag rules (``rules_engine.draft_pack``) for that patient;
* one demo patient on the first number in ``TWILIO_ALLOWED_TO_NUMBERS``, with an
  *active* programme and granted consents, so "Generate call" is accepted.

Safe to run repeatedly: anything that already exists is left alone. Refuses to run
unless ``ENVIRONMENT=development`` — the demo patient carries a real phone number.
Nothing here makes a clinical decision; it only creates records.
"""

from __future__ import annotations

import datetime
import sys
import uuid
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from care_api.config import get_settings
from care_api.db import make_engine, make_session_factory
from care_api.db.enums import (
    AlertSeverity,
    ConsentPurpose,
    ConsentState,
    LanguageCode,
    ProgrammeStatus,
    RuleScopeKind,
)
from care_api.db.models import (
    Appointment,
    CareProgramme,
    Consent,
    Facility,
    Patient,
    Rule,
    RuleVersion,
    User,
)
from care_api.schemas.care_plan import AppointmentCreate
from care_api.schemas.consent import ConsentCreate
from care_api.schemas.onboarding import (
    FacilityCreate,
    PatientOnboardingCreate,
    UserRead,
)
from care_api.schemas.rules import RuleVersionCreate
from care_api.services.activation import activate_programme
from care_api.services.audit import record_audit_event
from care_api.services.care_plan import add_appointment, set_activated_components
from care_api.services.consent import capture_consent
from care_api.services.facilities import create_facility
from care_api.services.patients import register_patient
from care_api.services.rules import create_rule_version
from rules_engine.draft_pack import DRAFT_RULES

#: dashboard/src/api/http.ts's default acting user. Keep the two in step.
DEMO_CLINICIAN_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
DEMO_FACILITY_NAME = "Demo Clinic"
DEMO_PATIENT_NAME = "Demo Patient"
DEMO_NOTICE_VERSION = "dev-demo-v1"
_IST = ZoneInfo("Asia/Kolkata")

#: What ON-06 needs before a programme may activate (see services.activation).
_DEMO_CONSENT_PURPOSES = (
    ConsentPurpose.VOICE_CONTACT,
    ConsentPurpose.DATA_PROCESSING,
    ConsentPurpose.CALL_RECORDING,
)


@dataclass(frozen=True)
class DemoSeedResult:
    facility_id: uuid.UUID
    clinician_id: uuid.UUID
    patient_id: uuid.UUID
    programme_id: uuid.UUID


def seed_demo_data(
    session: Session,
    *,
    phone_e164: str,
    now: datetime.datetime,
    language: LanguageCode = LanguageCode.ENGLISH,
) -> DemoSeedResult:
    """Create whatever of the demo set is missing. Flushes; the caller commits."""
    clinician = session.get(User, DEMO_CLINICIAN_ID)
    if clinician is None:
        facility_id = _find_or_create_facility(session)
        clinician = User(
            id=DEMO_CLINICIAN_ID,
            facility_id=facility_id,
            full_name="Dr. Demo Clinician",
            role="clinician",
        )
        session.add(clinician)
        session.flush()
        record_audit_event(
            session,
            actor_kind="system",
            actor_id=None,
            patient_id=None,
            event_type="user.created",
            subject_table="users",
            subject_id=clinician.id,
            after=UserRead.model_validate(clinician).model_dump(mode="json"),
        )
    facility_id = clinician.facility_id

    # Patient-scoped tables are row-level secured: scope this session to the
    # clinician exactly as api/deps.py::get_actor_context does for a request.
    for key, value in (
        ("app.current_user_id", str(clinician.id)),
        ("app.current_facility_id", str(facility_id)),
        ("app.current_role", clinician.role),
    ):
        session.execute(text("SELECT set_config(:k, :v, true)"), {"k": key, "v": value})

    patient = session.scalars(select(Patient).where(Patient.phone_e164 == phone_e164)).first()
    if patient is None:
        starts_on = now.astimezone(_IST).date()
        registered = register_patient(
            session,
            PatientOnboardingCreate(
                facility_id=facility_id,
                full_name=DEMO_PATIENT_NAME,
                phone_e164=phone_e164,
                preferred_language=language,
                starts_on=starts_on,
                ends_on=starts_on + datetime.timedelta(days=30),
                diagnosis="Demo patient (not real clinical data)",
                treating_user_id=clinician.id,
            ),
            actor_user_id=clinician.id,
            actor_facility_id=facility_id,
        )
        patient_id = registered.patient.id
    else:
        patient_id = patient.id

    programme = session.scalars(
        select(CareProgramme)
        .where(CareProgramme.patient_id == patient_id)
        .order_by(CareProgramme.created_at.desc())
        .limit(1)
    ).first()
    if programme is None or programme.status not in (ProgrammeStatus.DRAFT, ProgrammeStatus.ACTIVE):
        raise RuntimeError(
            "the demo patient's programme is not draft or active; "
            "remove the demo patient or pick another phone number"
        )

    for purpose in _DEMO_CONSENT_PURPOSES:
        _ensure_consent(session, patient_id, purpose, clinician_id=clinician.id, now=now)

    if programme.status is ProgrammeStatus.DRAFT:
        # The lightest care-plan component that satisfies ON-06: one appointment.
        has_appointment = session.scalars(
            select(Appointment.id).where(Appointment.programme_id == programme.id).limit(1)
        ).first()
        if has_appointment is None:
            add_appointment(
                session,
                AppointmentCreate(
                    programme_id=programme.id,
                    kind="follow_up",
                    scheduled_for=now + datetime.timedelta(days=7),
                    location="Demo Clinic",
                ),
                actor_user_id=clinician.id,
            )
        set_activated_components(
            session, programme.id, ["appointments"], actor_user_id=clinician.id
        )
        activate_programme(session, programme.id, actor_user_id=clinician.id)

    ensure_draft_rules(session, patient_id, clinician_id=clinician.id)

    return DemoSeedResult(
        facility_id=facility_id,
        clinician_id=clinician.id,
        patient_id=patient_id,
        programme_id=programme.id,
    )


def ensure_draft_rules(session: Session, patient_id: uuid.UUID, *, clinician_id: uuid.UUID) -> None:
    """Create the draft rules for this patient if they are not there yet.

    Scoped to the demo patient, not global: the rules engine has no facility
    scope, and unsigned draft rules must not fire for anyone else. A rule that
    already exists for this patient is left alone, so re-running never piles up
    versions or overwrites a clinician's edit."""
    for draft in DRAFT_RULES:
        latest_scope_ref = session.scalars(
            select(RuleVersion.scope_ref)
            .join(Rule, Rule.id == RuleVersion.rule_id)
            .where(Rule.key == draft.rule_key)
            .order_by(RuleVersion.version.desc())
            .limit(1)
        ).first()
        if latest_scope_ref == patient_id:
            continue
        create_rule_version(
            session,
            RuleVersionCreate(
                rule_key=draft.rule_key,
                scope_kind=RuleScopeKind.PATIENT,
                scope_ref=patient_id,
                condition=draft.condition,
                severity=AlertSeverity(draft.severity),
                sla_minutes=draft.sla_minutes,
                pathway=list(draft.pathway),
            ),
            actor_user_id=clinician_id,
        )


def _find_or_create_facility(session: Session) -> uuid.UUID:
    existing = session.scalars(
        select(Facility.id).where(Facility.name == DEMO_FACILITY_NAME).limit(1)
    ).first()
    if existing is not None:
        return existing
    return create_facility(
        session, FacilityCreate(name=DEMO_FACILITY_NAME), actor_user_id=DEMO_CLINICIAN_ID
    ).id


def _ensure_consent(
    session: Session,
    patient_id: uuid.UUID,
    purpose: ConsentPurpose,
    *,
    clinician_id: uuid.UUID,
    now: datetime.datetime,
) -> None:
    current = session.scalars(
        select(Consent.state).where(Consent.patient_id == patient_id, Consent.purpose == purpose)
    ).first()
    if current is ConsentState.GRANTED:
        return
    capture_consent(
        session,
        ConsentCreate(
            patient_id=patient_id,
            purpose=purpose,
            state=ConsentState.GRANTED,
            notice_version=DEMO_NOTICE_VERSION,
            notice_language=LanguageCode.ENGLISH,
            granted_at=now,
            captured_by_user_id=clinician_id,
        ),
        actor_user_id=clinician_id,
    )


def _first_allowed_number(raw: str) -> str | None:
    for part in raw.split(","):
        if part.strip():
            return part.strip()
    return None


def _mask(phone: str) -> str:
    return f"{phone[:3]}{'*' * max(len(phone) - 7, 0)}{phone[-4:]}"


def main() -> int:
    settings = get_settings()
    if settings.environment != "development":
        print("Refusing to seed: ENVIRONMENT must be 'development'.", file=sys.stderr)
        return 1
    phone = _first_allowed_number(settings.twilio_allowed_to_numbers)
    if phone is None:
        print(
            "Set TWILIO_ALLOWED_TO_NUMBERS in .env first (your own phone, E.164 like +91...).",
            file=sys.stderr,
        )
        return 1

    engine = make_engine(settings.database_url)
    session = make_session_factory(engine)()
    try:
        result = seed_demo_data(session, phone_e164=phone, now=datetime.datetime.now(datetime.UTC))
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
        engine.dispose()

    print("Demo data is ready.")
    print(f"  clinician (acting user) : {result.clinician_id}")
    print(f"  facility                : {result.facility_id}")
    print(f"  demo patient            : {result.patient_id}  ({_mask(phone)})")
    print("Open the dashboard > Patients > Demo Patient, then press Generate call.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
