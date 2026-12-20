"""MD-07/KQ-03: the ONLY sanctioned way to resolve a dosage, diagnosis,
prognosis or treatment-change question.

CLAUDE.md: "Let the model answer a question about dosage, diagnosis,
prognosis or treatment change" is on the list of things this repo must never
do. This module is the fixed, non-model path that replaces that never-allowed
one. Structurally it cannot reach a model — ``handle_clinical_question``'s
signature has no model/provider parameter anywhere; its body is a fixed
content-library lookup (``resolve_for_speech`` on the fixed key
``refusal.clinical_question``) plus two audit-trail writes, nothing else.

Every call also writes a ``ContentGap`` row (``routed_to="clinician"``) and one
``audit_log`` row — reusing KQ-05's existing model and care-api's
``record_audit_event``, no schema change.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from care_api.db.enums import LanguageCode
from care_api.db.models import ContentGap
from care_api.schemas.events import ContentGapRead
from care_api.services.audit import record_audit_event
from content_service.resolution import ResolvedContent, resolve_for_speech

CLINICAL_QUESTION_KEY = "refusal.clinical_question"


def handle_clinical_question(
    session: Session,
    *,
    question_verbatim: str,
    language: LanguageCode,
    environment: str,
    allow_draft_content: bool,
    patient_id: uuid.UUID | None = None,
    call_id: uuid.UUID | None = None,
) -> ResolvedContent:
    """MD-07: resolve the fixed approved response and raise the mandatory
    clinician-routing event. Never varies its output by ``question_verbatim``
    — the same fixed content is returned for any dosage, diagnosis, prognosis
    or treatment-change question, in a given language."""
    resolved = resolve_for_speech(
        session,
        key=CLINICAL_QUESTION_KEY,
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
        event_type="clinical_question.routed_to_clinician",
        subject_table="content_gaps",
        subject_id=gap.id,
        after=ContentGapRead.model_validate(gap).model_dump(mode="json"),
    )
    return resolved
