"""4.3: retention rules applied on consent withdrawal.

CLAUDE.md: never guess or default a value the patient didn't clearly
give. Retention periods are exactly that kind of value — ``.env.example``
already flags ``RECORDINGS_RETENTION_DAYS`` as "a policy decision — do not
guess it," deliberately blank. So this module never invents a number: an
unconfigured purpose is retained (db/schema.sql's own default posture —
"nothing is deleted, only superseded or erased on consent withdrawal under
an explicit retention policy") until someone supplies one, and that decision
is itself written to the audit trail so it's visible, not a silent no-op.
"""

from __future__ import annotations

import datetime
import enum
import os
import uuid
from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy.orm import Session

from care_api.db.enums import ConsentPurpose
from care_api.services.audit import record_audit_event


def default_retention_days_by_purpose() -> dict[ConsentPurpose, int]:
    """Read fresh (not a module-level constant) so a test can
    monkeypatch the environment — only ``call_recording`` has a configured
    policy anywhere in this codebase today (``RECORDINGS_RETENTION_DAYS``);
    every other purpose is unconfigured, i.e. retained, until a policy
    is supplied."""
    raw = os.environ.get("RECORDINGS_RETENTION_DAYS", "").strip()
    if not raw:
        return {}
    return {ConsentPurpose.CALL_RECORDING: int(raw)}


class RetentionOutcome(enum.StrEnum):
    #: No retention-days policy is configured for this purpose — the data
    #: stays, exactly as it would have anyway (nothing is deleted by default).
    RETAINED_PENDING_POLICY = "retained_pending_policy"
    #: A policy number IS configured — the eligible data is due for erasure
    #: at ``erase_after`` (a future date, computed here; a separate process
    #: not yet built actually erases it once that date passes).
    ERASE_AFTER = "erase_after"


@dataclass(frozen=True)
class RetentionDecision:
    outcome: RetentionOutcome
    erase_after: datetime.date | None = None


def decide_retention(
    purpose: ConsentPurpose,
    *,
    now: datetime.datetime,
    retention_days_by_purpose: Mapping[ConsentPurpose, int],
) -> RetentionDecision:
    """Pure: no I/O, no guessing — a purpose with no configured number is
    ``RETAINED_PENDING_POLICY``, full stop."""
    days = retention_days_by_purpose.get(purpose)
    if days is None:
        return RetentionDecision(RetentionOutcome.RETAINED_PENDING_POLICY)
    return RetentionDecision(
        RetentionOutcome.ERASE_AFTER, erase_after=now.date() + datetime.timedelta(days=days)
    )


def apply_withdrawal_retention(
    session: Session,
    *,
    patient_id: uuid.UUID,
    consent_id: uuid.UUID,
    purpose: ConsentPurpose,
    now: datetime.datetime,
    retention_days_by_purpose: Mapping[ConsentPurpose, int],
) -> RetentionDecision:
    """Called from ``services.consent.capture_consent`` right after a
    withdrawal is captured. Writes the decision to ``audit_log`` against the
    ``consents`` row that was just withdrawn — the decision itself is part of
    what a reconstruction of this patient's history must show, even though
    (today) no purpose has a configured number and every call resolves to
    ``RETAINED_PENDING_POLICY``."""
    decision = decide_retention(
        purpose, now=now, retention_days_by_purpose=retention_days_by_purpose
    )
    record_audit_event(
        session,
        actor_kind="system",
        actor_id=None,
        patient_id=patient_id,
        event_type=f"retention.{decision.outcome.value}",
        subject_table="consents",
        subject_id=consent_id,
        after={
            "purpose": purpose.value,
            "outcome": decision.outcome.value,
            "erase_after": decision.erase_after.isoformat() if decision.erase_after else None,
        },
    )
    return decision
