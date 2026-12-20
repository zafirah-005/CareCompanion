"""Write each call turn as it happens — not buffered until hang-up.

Every function here **commits**, not just flushes: a mid-conversation crash
must leave whatever was already said/captured durably on disk, so a future
resume (dialogue-engine, Phase 2.1) has something real to resume from. This is
a deliberately different unit-of-work contract from ``care_api.services``
(which flushes and lets the caller/HTTP request commit) — there is no
request/response boundary here, only the call itself.
"""

from __future__ import annotations

import datetime
import logging
import uuid
import zoneinfo
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from care_api.db.enums import (
    CallDirection,
    CallDisposition,
    CaptureState,
    LanguageCode,
    SymptomTrend,
)
from care_api.db.models import CallAttempt, CallTurn, SymptomReport
from care_api.services.audit import record_audit_event
from care_api.services.call_alerts import raise_alerts_for_call
from dialogue_engine.checkin import SymptomObservation

_log = logging.getLogger(__name__)

#: CLAUDE.md: "Store times in UTC; render in Asia/Kolkata." A symptom report's
#: ``reported_on`` is the patient's calendar day, not the server's.
_PATIENT_TZ = zoneinfo.ZoneInfo("Asia/Kolkata")

#: The dialogue node whose settled turn is the last thing a finished check-in
#: says (voice_runner.dialogue.CLOSING_CONTENT_KEY's node).
_CLOSING_NODE_ID = "closing"

# Kept only for callers/tests still on the Phase 1.5 walking-skeleton script.
# The real dialogue-engine flows pass their own purpose (e.g.
# dialogue_engine.checkin.CheckInKind.MORNING.value == "morning_checkin").
STUB_CHECKIN_PURPOSE = "stub_checkin"


def open_call_attempt(
    session: Session,
    *,
    patient_id: uuid.UUID,
    programme_id: uuid.UUID,
    language: LanguageCode,
    purpose: str = STUB_CHECKIN_PURPOSE,
) -> CallAttempt:
    attempt = CallAttempt(
        patient_id=patient_id,
        programme_id=programme_id,
        direction=CallDirection.OUTBOUND,
        purpose=purpose,
        language_used=language,
        started_at=datetime.datetime.now(datetime.UTC),
    )
    session.add(attempt)
    session.commit()
    return attempt


def record_turn(
    session: Session,
    *,
    call_id: uuid.UUID,
    sequence: int,
    node_id: str,
    slot: str | None = None,
    raw_asr: str | None = None,
    normalised_value: Any = None,
    capture: CaptureState = CaptureState.NOT_CAPTURED,
    reask_count: int = 0,
    prompt_content_id: uuid.UUID | None = None,
    prompt_content_version: int | None = None,
) -> CallTurn:
    turn = CallTurn(
        call_id=call_id,
        sequence=sequence,
        node_id=node_id,
        slot=slot,
        raw_asr=raw_asr,
        normalised_value=normalised_value,
        capture=capture,
        reask_count=reask_count,
        prompt_content_id=prompt_content_id,
        prompt_content_version=prompt_content_version,
    )
    session.add(turn)
    session.commit()
    return turn


def set_language_used(
    session: Session, *, call_id: uuid.UUID, language: LanguageCode
) -> None:
    """The language the call is actually in. ``open_call_attempt`` records the
    patient's preferred language; the handshake or a mid-call switch can change
    it, and Recent calls shows this column, so keep it in step. Commits."""
    session.execute(
        update(CallAttempt).where(CallAttempt.id == call_id).values(language_used=language)
    )
    session.commit()


def set_carrier_call_id(session: Session, call: CallAttempt, carrier_call_id: str) -> CallAttempt:
    call.carrier_call_id = carrier_call_id
    session.commit()
    return call


def set_disposition(
    session: Session, call: CallAttempt, disposition: CallDisposition
) -> CallAttempt:
    """CM-07: every attempt gets a disposition, including ones that never connected."""
    call.disposition = disposition
    session.commit()
    return call


def close_call_attempt(session: Session, call: CallAttempt) -> CallAttempt:
    call.ended_at = datetime.datetime.now(datetime.UTC)
    session.commit()
    return call


def close_stale_calls(
    session: Session, *, now: datetime.datetime, max_age: datetime.timedelta
) -> list[uuid.UUID]:
    """Safety net: end every call still open (no ``ended_at``) after ``max_age``.
    One that never got a disposition becomes ``disconnected``; one that already
    has one keeps it. Answers already saved are not touched. Returns the ids."""
    started = func.coalesce(CallAttempt.started_at, CallAttempt.created_at)
    stale = session.scalars(
        select(CallAttempt).where(CallAttempt.ended_at.is_(None), started < now - max_age)
    ).all()
    for call in stale:
        if call.disposition is None:
            call.disposition = CallDisposition.DISCONNECTED
        call.ended_at = now
    session.commit()
    return [call.id for call in stale]


def previous_symptom_severity(
    session: Session, *, patient_id: uuid.UUID, symptom: str, before_call_id: uuid.UUID
) -> int | None:
    """The severity last recorded with ``capture == 'value'`` for this symptom
    on an earlier call — the input ``dialogue_engine.checkin.classify_trend``
    needs. ``None`` where there is none (so the trend is ``unknown``, never
    assumed unchanged)."""
    return session.scalars(
        select(SymptomReport.severity)
        .where(
            SymptomReport.patient_id == patient_id,
            SymptomReport.symptom == symptom,
            SymptomReport.capture == CaptureState.VALUE,
            SymptomReport.severity.is_not(None),
            SymptomReport.call_id != before_call_id,
        )
        .order_by(SymptomReport.created_at.desc())
        .limit(1)
    ).first()


def record_symptom_report(
    session: Session,
    *,
    patient_id: uuid.UUID,
    call_id: uuid.UUID,
    observation: SymptomObservation,
) -> SymptomReport:
    """CI-04: persist one settled answer the moment it is settled, linked to
    the patient and the call. Commits, like every function here, so a crash
    after this answer keeps it. The three-state ``capture`` is stored as the
    dialogue settled it — a refused or un-heard answer is never turned into a
    number."""
    report = SymptomReport(
        patient_id=patient_id,
        symptom=observation.symptom,
        is_configured=observation.is_configured,
        capture=CaptureState(observation.capture.value),
        severity=observation.severity,
        trend=SymptomTrend(observation.trend.value),
        verbatim=observation.verbatim,
        reported_on=datetime.datetime.now(_PATIENT_TZ).date(),
        call_id=call_id,
    )
    session.add(report)
    session.flush()
    record_audit_event(
        session,
        actor_kind="system",
        actor_id=None,
        patient_id=patient_id,
        event_type="symptom_report.recorded",
        subject_table="symptom_reports",
        subject_id=report.id,
        after={
            "call_id": str(call_id),
            "symptom": report.symptom,
            "capture": report.capture.value,
            "severity": report.severity,
        },
    )
    session.commit()
    return report


def raise_call_alerts(session: Session, *, patient_id: uuid.UUID, call_id: uuid.UUID) -> int:
    """Run the rules engine over what this call has saved and store the alerts
    it returns. Commits. Called after each saved answer and again when the call
    ends (one rule raises at most one alert per call, so twice is safe).

    A failure here must not drop the call or lose the answers already saved, but
    it must not pass silently either: it is logged with ids only (never speech),
    and the end-of-call pass tries again."""
    try:
        raised = raise_alerts_for_call(
            session,
            patient_id=patient_id,
            call_id=call_id,
            now=datetime.datetime.now(datetime.UTC),
        )
        session.commit()
    except Exception as exc:
        session.rollback()
        _log.error(
            "alert evaluation failed call_id=%s error=%s", call_id, type(exc).__name__
        )
        return 0
    return len(raised)


def finalise_disposition(session: Session, call: CallAttempt) -> CallAttempt:
    """CM-07: give a call that connected a disposition from what was actually
    recorded — never assumed. The closing line having been spoken means the
    check-in ran to the end; any other answered turn means it stopped part-way;
    nothing answered means the line dropped. An attempt that already has a
    disposition (no answer, unreachable) is left as it is."""
    if call.disposition is not None:
        return call
    turns = session.scalars(select(CallTurn).where(CallTurn.call_id == call.id)).all()
    if any(turn.node_id == _CLOSING_NODE_ID for turn in turns):
        disposition = CallDisposition.COMPLETED
    elif any(turn.raw_asr is not None for turn in turns):
        disposition = CallDisposition.PARTIAL
    else:
        disposition = CallDisposition.DISCONNECTED
    return set_disposition(session, call, disposition)
