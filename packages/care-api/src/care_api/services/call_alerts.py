"""Raise alerts for the answers a call has saved.

The rules engine decides; this module only gathers the facts, hands them to
``evaluate_rules`` and stores whatever alerts the engine returns. The language
model is nowhere near it.

It runs after an answer is saved and again when the call ends, so it is safe to
run twice: one rule version raises at most one alert per call. Only symptoms
asked on *this* call are in the snapshot, so an old answer from a previous call
can never raise an alert for today's call. ``hot`` rules are skipped here: they
fire mid-call and record their own alert.
"""

from __future__ import annotations

import datetime
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.models import Alert
from care_api.schemas.events import AlertRead
from care_api.services.alerts import record_alert
from care_api.services.fact_snapshot import build_fact_snapshot
from care_api.services.rules import evaluate_rules


def raise_alerts_for_call(
    session: Session, *, patient_id: uuid.UUID, call_id: uuid.UUID, now: datetime.datetime
) -> list[AlertRead]:
    """Flushes; the caller commits."""
    facts = build_fact_snapshot(session, patient_id, now=now, symptoms_from_call_id=call_id)
    raised: list[AlertRead] = []
    for engine_alert, rule_version in evaluate_rules(session, facts=facts, now=now):
        if engine_alert.hot:
            continue
        already_raised = session.scalars(
            select(Alert.id).where(
                Alert.triggered_by_call_id == call_id,
                Alert.rule_version_id == rule_version.db_id,
            )
        ).first()
        if already_raised is not None:
            continue
        raised.append(
            record_alert(
                session,
                engine_alert=engine_alert,
                rule_version=rule_version,
                triggered_by_call_id=call_id,
            )
        )
    return raised
