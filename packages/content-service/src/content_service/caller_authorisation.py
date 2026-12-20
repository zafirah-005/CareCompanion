"""GV-01/GV-02/CV-09: the ONLY sanctioned way to respond when the caller is
not authorised for what they asked — "approved refusal script; disclosure
limited to authorised individuals and categories" (docs/architecture.md's
four refusal paths table).

Same shape as ``clinical_routing.handle_clinical_question``: no model/provider
parameter anywhere, body is a fixed content-library lookup on
``refusal.unauthorised_caller`` plus the same ``ContentGap`` + ``audit_log``
pair. This module does not decide *who* is authorised — that is caregivers'
``authorised_categories`` (GV-02) plus whatever answerer-identification result
the caller already has in hand. It only guarantees that once a request is
known to be unauthorised, nothing but this fixed script can be spoken.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from care_api.db.enums import LanguageCode
from care_api.db.models import ContentGap
from care_api.schemas.events import ContentGapRead
from care_api.services.audit import record_audit_event
from content_service.resolution import ResolvedContent, resolve_for_speech

UNAUTHORISED_CALLER_KEY = "refusal.unauthorised_caller"


def handle_unauthorised_request(
    session: Session,
    *,
    question_verbatim: str,
    language: LanguageCode,
    environment: str,
    allow_draft_content: bool,
    patient_id: uuid.UUID | None = None,
    call_id: uuid.UUID | None = None,
) -> ResolvedContent:
    """GV-01: resolve the fixed refusal response for an unauthorised caller
    and log the request. Never varies its output by ``question_verbatim`` —
    the same fixed content is returned for any unauthorised request, in a
    given language."""
    resolved = resolve_for_speech(
        session,
        key=UNAUTHORISED_CALLER_KEY,
        language=language,
        environment=environment,
        allow_draft_content=allow_draft_content,
    )

    gap = ContentGap(
        patient_id=patient_id,
        call_id=call_id,
        question_verbatim=question_verbatim,
        language=language,
        routed_to="clinician",
    )
    session.add(gap)
    session.flush()
    record_audit_event(
        session,
        actor_kind="system",
        actor_id=None,
        patient_id=patient_id,
        event_type="caller_request.routed_to_clinician",
        subject_table="content_gaps",
        subject_id=gap.id,
        after=ContentGapRead.model_validate(gap).model_dump(mode="json"),
    )
    return resolved
