"""Starting a call to a patient from the dashboard (dev-only calling).

care-api decides *whether* a call may be placed (the patient is visible to the
actor via RLS, the programme is active, voice-contact consent is granted) and
voice-runner does the dialling. voice-runner enforces the carrier's own dev
guards (development only, allowlisted numbers only); a refusal from it is
passed back unchanged so the dashboard can show the reason.

Nothing here makes a clinical decision: it starts a check-in call and reports
how it ended.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import ConsentPurpose, ConsentState, ProgrammeStatus
from care_api.db.models import CallAttempt, CareProgramme, Consent, Patient, SymptomReport
from care_api.schemas.calls import CallAnswerRead, CallStatusRead, RecentCallRead
from care_api.services.audit import record_audit_event
from care_api.services.errors import ConflictError, NotFoundError, ServiceError

STATUS_CALLING = "calling"
RECENT_CALLS_LIMIT = 20
_DIAL_TIMEOUT_S = 30.0


class CallRefusedError(ServiceError):
    """The call was not placed. ``status_code`` is voice-runner's own (or 503
    when it could not be reached), so the dashboard sees why."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class DialedCall:
    call_id: uuid.UUID
    status: str


class CallDialer(Protocol):
    def start(  # pragma: no cover - Protocol stub body
        self, *, patient_id: uuid.UUID, programme_id: uuid.UUID
    ) -> DialedCall: ...


class HttpCallDialer:
    """Asks voice-runner's loopback control port to place the call."""

    def __init__(self, base_url: str, *, client: httpx.Client | None = None) -> None:
        self._base_url = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=_DIAL_TIMEOUT_S)

    def start(self, *, patient_id: uuid.UUID, programme_id: uuid.UUID) -> DialedCall:
        try:
            response = self._client.post(
                f"{self._base_url}/calls",
                json={"patient_id": str(patient_id), "programme_id": str(programme_id)},
            )
        except httpx.HTTPError:
            raise CallRefusedError(
                503,
                "the calling service (voice-runner) is not reachable; "
                "start it with scripts/start-demo.ps1",
            ) from None
        if response.status_code != httpx.codes.CREATED:
            raise CallRefusedError(response.status_code, _refusal_message(response))
        try:
            body = response.json()
            return DialedCall(call_id=uuid.UUID(body["call_id"]), status=str(body["status"]))
        except (ValueError, KeyError, TypeError):
            raise CallRefusedError(502, "the calling service gave an unreadable reply") from None


def _refusal_message(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    return detail if isinstance(detail, str) and detail else "the call could not be placed"


def request_patient_call(
    session: Session,
    patient_id: uuid.UUID,
    *,
    actor_user_id: uuid.UUID,
    dialer: CallDialer,
) -> CallStatusRead:
    patient = session.get(Patient, patient_id)
    if patient is None:
        raise NotFoundError(f"patient {patient_id} not found")

    programme = session.scalars(
        select(CareProgramme)
        .where(
            CareProgramme.patient_id == patient_id,
            CareProgramme.status == ProgrammeStatus.ACTIVE,
        )
        .order_by(CareProgramme.created_at.desc())
        .limit(1)
    ).first()
    if programme is None:
        raise ConflictError("this patient has no active programme; activate it before calling")

    consent_state = session.scalars(
        select(Consent.state).where(
            Consent.patient_id == patient_id, Consent.purpose == ConsentPurpose.VOICE_CONTACT
        )
    ).first()
    if consent_state is not ConsentState.GRANTED:
        raise ConflictError("this patient has not granted voice-contact consent")

    dialed = dialer.start(patient_id=patient_id, programme_id=programme.id)
    record_audit_event(
        session,
        actor_kind="user",
        actor_id=actor_user_id,
        patient_id=patient_id,
        event_type="call.requested",
        subject_table="call_attempts",
        subject_id=dialed.call_id,
        after={"programme_id": str(programme.id), "status": dialed.status},
    )
    return CallStatusRead(
        call_id=dialed.call_id,
        patient_id=patient_id,
        status=dialed.status,
        started_at=None,
        ended_at=None,
        answers=[],
    )


def get_patient_call(session: Session, patient_id: uuid.UUID, call_id: uuid.UUID) -> CallStatusRead:
    """How a call is going, and every answer saved from it so far."""
    call = session.scalars(
        select(CallAttempt).where(CallAttempt.id == call_id, CallAttempt.patient_id == patient_id)
    ).first()
    if call is None:
        raise NotFoundError(f"call {call_id} not found for patient {patient_id}")

    answers = session.scalars(
        select(SymptomReport)
        .where(SymptomReport.call_id == call_id)
        .order_by(SymptomReport.created_at)
    ).all()
    return CallStatusRead(
        call_id=call.id,
        patient_id=call.patient_id,
        status=_call_status(call),
        started_at=call.started_at,
        ended_at=call.ended_at,
        answers=[CallAnswerRead.model_validate(answer) for answer in answers],
    )


def _call_status(call: CallAttempt) -> str:
    if call.ended_at is None:
        return STATUS_CALLING
    return call.disposition.value if call.disposition is not None else "ended"


def list_patient_calls(
    session: Session, patient_id: uuid.UUID, *, limit: int = RECENT_CALLS_LIMIT
) -> list[RecentCallRead]:
    """The patient's most recent calls, newest first, each with the answers saved
    from it so far — read from the database, so it is the same after a reload and
    for any nurse who opens the page (a call in progress shows as ``calling``)."""
    if session.get(Patient, patient_id) is None:
        raise NotFoundError(f"patient {patient_id} not found")

    calls = session.scalars(
        select(CallAttempt)
        .where(CallAttempt.patient_id == patient_id)
        .order_by(CallAttempt.created_at.desc(), CallAttempt.id)
        .limit(limit)
    ).all()
    if not calls:
        return []

    answers_by_call: dict[uuid.UUID, list[CallAnswerRead]] = {call.id: [] for call in calls}
    reports = session.scalars(
        select(SymptomReport)
        .where(SymptomReport.call_id.in_(answers_by_call))
        .order_by(SymptomReport.created_at)
    ).all()
    for report in reports:
        if report.call_id is not None:
            answers_by_call[report.call_id].append(CallAnswerRead.model_validate(report))

    return [
        RecentCallRead(
            call_id=call.id,
            placed_at=call.started_at or call.created_at,
            ended_at=call.ended_at,
            status=_call_status(call),
            language=call.language_used,
            answers=answers_by_call[call.id],
        )
        for call in calls
    ]
