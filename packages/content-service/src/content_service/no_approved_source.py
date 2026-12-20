"""KQ-02/KQ-05: the ONLY sanctioned way to resolve a question with no approved
content source — "say plainly it is unavailable, generate nothing, offer
routing, log the question verbatim" (docs/architecture.md's four refusal
paths table).

Same shape as ``clinical_routing.handle_clinical_question``: no model/provider
parameter anywhere, body is a fixed content-library lookup on
``refusal.no_source`` plus the same ``ContentGap`` + ``audit_log`` pair.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from care_api.db.enums import LanguageCode
from care_api.db.models import ContentGap
from care_api.schemas.events import ContentGapRead
from care_api.services.audit import record_audit_event
from content_service.resolution import ResolvedContent, resolve_for_speech

NO_APPROVED_SOURCE_KEY = "refusal.no_source"


def handle_no_approved_source(
    session: Session,
    *,
    question_verbatim: str,
    language: LanguageCode,
    environment: str,
    allow_draft_content: bool,
    patient_id: uuid.UUID | None = None,
    call_id: uuid.UUID | None = None,
) -> ResolvedContent:
    """KQ-02: resolve the fixed "no approved answer" response and log the
    question for content-gap follow-up. Never varies its output by
    ``question_verbatim`` — the same fixed content is returned for any
    off-library question, in a given language."""
    resolved = resolve_for_speech(
        session,
        key=NO_APPROVED_SOURCE_KEY,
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
        event_type="question.routed_to_clinician",
        subject_table="content_gaps",
        subject_id=gap.id,
        after=ContentGapRead.model_validate(gap).model_dump(mode="json"),
    )
    return resolved
