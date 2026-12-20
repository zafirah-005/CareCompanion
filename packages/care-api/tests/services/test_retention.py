"""4.3: retention rules applied on consent withdrawal — pure decision plus
the audited write. Never guesses a number; ``RECORDINGS_RETENTION_DAYS`` is
the one configured policy anywhere in this repo today.
"""

from __future__ import annotations

import datetime
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import ConsentPurpose
from care_api.db.models import AuditLog
from care_api.schemas.onboarding import PatientOnboardingResult
from care_api.services.retention import (
    RetentionOutcome,
    apply_withdrawal_retention,
    decide_retention,
    default_retention_days_by_purpose,
)

_NOW = datetime.datetime(2026, 9, 18, 12, 0, tzinfo=datetime.UTC)


def test_decide_retention_with_no_configured_policy_is_retained() -> None:
    decision = decide_retention(
        ConsentPurpose.DATA_PROCESSING, now=_NOW, retention_days_by_purpose={}
    )
    assert decision.outcome is RetentionOutcome.RETAINED_PENDING_POLICY
    assert decision.erase_after is None


def test_decide_retention_with_a_configured_policy_computes_erase_after() -> None:
    decision = decide_retention(
        ConsentPurpose.CALL_RECORDING,
        now=_NOW,
        retention_days_by_purpose={ConsentPurpose.CALL_RECORDING: 30},
    )
    assert decision.outcome is RetentionOutcome.ERASE_AFTER
    assert decision.erase_after == datetime.date(2026, 10, 18)


def test_default_retention_days_by_purpose_is_empty_when_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("RECORDINGS_RETENTION_DAYS", raising=False)
    assert default_retention_days_by_purpose() == {}


def test_default_retention_days_by_purpose_reads_call_recording_when_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RECORDINGS_RETENTION_DAYS", "90")
    assert default_retention_days_by_purpose() == {ConsentPurpose.CALL_RECORDING: 90}


def test_apply_withdrawal_retention_audits_an_erase_after_decision(
    db_session: Session, registered_patient: PatientOnboardingResult
) -> None:
    decision = apply_withdrawal_retention(
        db_session,
        patient_id=registered_patient.patient.id,
        consent_id=uuid.uuid4(),
        purpose=ConsentPurpose.CALL_RECORDING,
        now=_NOW,
        retention_days_by_purpose={ConsentPurpose.CALL_RECORDING: 30},
    )
    assert decision.outcome is RetentionOutcome.ERASE_AFTER

    entry = db_session.execute(
        select(AuditLog).where(AuditLog.event_type == "retention.erase_after")
    ).scalar_one()
    assert entry.after_value is not None
    assert entry.after_value["erase_after"] == "2026-10-18"
