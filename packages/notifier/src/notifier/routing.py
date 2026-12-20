"""GV-02 / ES-04: turn one pathway role name into the consented recipient to
deliver to on that channel — or ``None`` when this role has nobody consented
to receive it right now, which is a real, expected outcome (a patient with no
registered caregiver, or one who has not granted disclosure), never an error.

A rule's ``pathway`` (e.g. ``["caregiver", "treating_doctor"]``) is clinician-
authored data (CLAUDE.md), but it only names *roles* — resolving a role to an
actual phone number or dashboard user, gated by consent, is deliberately kept
out of the rule itself and done fresh at send time, since who is authorised to
receive it can change after the rule was written.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import ConsentPurpose, ConsentState
from care_api.db.models import Caregiver, Consent, Patient

#: The only pathway roles this notifier knows how to resolve. A rule
#: authoring an unknown role is a clinician-authoring error, caught here
#: rather than silently skipped (CLAUDE.md: never guess).
CAREGIVER_ROLE = "caregiver"
TREATING_DOCTOR_ROLE = "treating_doctor"

# GV-02: the caregiver-disclosure category a caregiver must be authorised for
# to receive an alert notification at all.
_ALERTS_CATEGORY = "alerts"


class UnknownPathwayRoleError(ValueError):
    def __init__(self, role: str) -> None:
        super().__init__(f"no recipient resolution for pathway role {role!r}")


@dataclass(frozen=True)
class Recipient:
    role: str
    channel: str
    to: str  # phone number (sms) or a user id string (dashboard)
    caregiver_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None


def resolve_recipient(session: Session, *, patient_id: uuid.UUID, role: str) -> Recipient | None:
    if role == CAREGIVER_ROLE:
        return _resolve_caregiver(session, patient_id)
    if role == TREATING_DOCTOR_ROLE:
        return _resolve_treating_doctor(session, patient_id)
    raise UnknownPathwayRoleError(role)


def _consented_caregivers(session: Session, patient_id: uuid.UUID) -> list[Caregiver]:
    """GV-02: this patient's caregivers, but only once CAREGIVER_DISCLOSURE
    consent is granted — an empty list otherwise, never a partial one."""
    disclosure = session.execute(
        select(Consent).where(
            Consent.patient_id == patient_id,
            Consent.purpose == ConsentPurpose.CAREGIVER_DISCLOSURE,
        )
    ).scalar_one_or_none()
    if disclosure is None or disclosure.state is not ConsentState.GRANTED:
        return []
    return list(
        session.execute(select(Caregiver).where(Caregiver.patient_id == patient_id)).scalars().all()
    )


def _resolve_caregiver(
    session: Session, patient_id: uuid.UUID, *, required_category: str = _ALERTS_CATEGORY
) -> Recipient | None:
    authorised = [
        c
        for c in _consented_caregivers(session, patient_id)
        if required_category in c.authorised_categories
    ]
    if not authorised:
        return None
    # Primary caregiver first, then registration order — a deterministic,
    # explainable pick rather than an arbitrary one.
    chosen = sorted(authorised, key=lambda c: (not c.is_primary, c.created_at))[0]
    return Recipient(
        role=CAREGIVER_ROLE, channel="sms", to=chosen.phone_e164, caregiver_id=chosen.id
    )


@dataclass(frozen=True)
class CaregiverSummaryRecipient:
    caregiver_id: uuid.UUID
    phone_e164: str
    #: The subset of the requested categories this caregiver is ACTUALLY
    #: authorised for — never assume "all" (GV-02).
    authorised_categories: frozenset[str]


def resolve_caregiver_for_daily_summary(
    session: Session, patient_id: uuid.UUID, *, categories: Sequence[str]
) -> CaregiverSummaryRecipient | None:
    """PR-01: the one caregiver a daily summary goes to, and which of
    ``categories`` they're actually authorised for. Same consent gate and
    same "primary, then registration order" tie-break as
    ``_resolve_caregiver`` — no consented caregiver, or one authorised for
    none of ``categories``, is a real, expected ``None``, never an error.
    """
    eligible = [
        c
        for c in _consented_caregivers(session, patient_id)
        if set(c.authorised_categories) & set(categories)
    ]
    if not eligible:
        return None
    chosen = sorted(eligible, key=lambda c: (not c.is_primary, c.created_at))[0]
    return CaregiverSummaryRecipient(
        caregiver_id=chosen.id,
        phone_e164=chosen.phone_e164,
        authorised_categories=frozenset(categories) & frozenset(chosen.authorised_categories),
    )


def _resolve_treating_doctor(session: Session, patient_id: uuid.UUID) -> Recipient | None:
    patient = session.get(Patient, patient_id)
    if patient is None or patient.treating_user_id is None:
        return None
    return Recipient(
        role=TREATING_DOCTOR_ROLE,
        channel="dashboard",
        to=str(patient.treating_user_id),
        user_id=patient.treating_user_id,
    )
