"""GV-03..05: every state-changing service call writes exactly one audit_log row.

``before``/``after`` must already be JSON-safe dicts — build them from a Read
schema (``SomeRead.model_validate(row).model_dump(mode="json")``) so UUIDs,
dates and Decimals serialise correctly. This module never UPDATEs a row; the
first migration's grants and trigger make that structurally unenforceable
for the application role anyway.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.models import AuditLog
from care_api.schemas.events import AuditLogRead


def record_audit_event(
    session: Session,
    *,
    actor_kind: str,
    actor_id: uuid.UUID | None,
    patient_id: uuid.UUID | None,
    event_type: str,
    subject_table: str,
    subject_id: uuid.UUID,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> AuditLog:
    entry = AuditLog(
        actor_kind=actor_kind,
        actor_id=actor_id,
        patient_id=patient_id,
        event_type=event_type,
        subject_table=subject_table,
        subject_id=subject_id,
        before_value=before,
        after_value=after,
    )
    session.add(entry)
    session.flush()
    return entry


def reconstruct_patient_history(
    session: Session,
    *,
    patient_id: uuid.UUID,
    start: datetime.datetime,
    end: datetime.datetime,
) -> list[AuditLogRead]:
    """4.3 hardening: every audit_log row for one patient in
    ``[start, end]``, oldest first — the read side of "the audit trail can
    reconstruct a patient's complete interaction history for any period."
    Uses the existing ``(patient_id, occurred_at DESC)`` index
    (db/schema.sql); this is also what 4.4's "reconstruction check on three
    random patients" is expected to call, not a one-off script."""
    rows = (
        session.execute(
            select(AuditLog)
            .where(
                AuditLog.patient_id == patient_id,
                AuditLog.occurred_at >= start,
                AuditLog.occurred_at <= end,
            )
            .order_by(AuditLog.occurred_at.asc())
        )
        .scalars()
        .all()
    )
    return [AuditLogRead.model_validate(row) for row in rows]
