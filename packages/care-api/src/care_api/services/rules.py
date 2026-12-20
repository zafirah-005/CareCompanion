"""ES-01..03: rule authoring (the one write path needed for 3.2) and pure
evaluation against a caller-built fact snapshot.

Evaluation itself never happens here — this module's only job is to fetch the
candidate ``rule_versions`` rows in scope for a patient, translate them into
``rules_engine``'s dataclasses (including decoding the stored JSONB condition
tree via ``rules_engine.serialization``), and hand them to the pure
``rules_engine.evaluate``. No I/O happens inside that call; only the
DB read before it and the alert-persistence after it (``services.alerts``) do
I/O. This is what CLAUDE.md means by "Pass the clock in as a parameter" —
``now`` always comes from the caller, never ``datetime.now()`` here.
"""

from __future__ import annotations

import datetime
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

import rules_engine
from care_api.db.enums import RuleScopeKind
from care_api.db.models import Patient, Rule, RuleVersion
from care_api.schemas.rules import (
    ConditionSet,
    RuleSummaryRead,
    RuleVersionCreate,
    RuleVersionSummary,
)
from care_api.services.audit import record_audit_event
from care_api.services.errors import InvalidRuleVersionError
from care_api.services.fact_snapshot import active_patient_ids, build_fact_snapshot
from rules_engine.facts import FactSnapshot
from rules_engine.serialization import condition_from_dict


@dataclass(frozen=True)
class ApplicableRuleVersion:
    """One DB ``rule_versions`` row, already translated for the engine, plus
    the fields ``services.alerts`` needs to persist an alert that fires from
    it (its own id) or ``voice_runner`` needs to speak a hot hit
    (``emergency_content_key``) — carried alongside rather than re-queried."""

    db_id: uuid.UUID
    rule_key: str
    emergency_content_key: str | None
    engine_version: rules_engine.RuleVersion


def create_rule_version(
    session: Session, payload: RuleVersionCreate, *, actor_user_id: uuid.UUID | None
) -> ApplicableRuleVersion:
    """Insert the next version for ``payload.rule_key`` (creating the ``rules``
    row on its first use). Versions are never updated in place — a new
    version row is how a rule changes, matching content-versions' own
    immutable-once-written discipline."""
    _validate(payload)

    rule = session.execute(select(Rule).where(Rule.key == payload.rule_key)).scalar_one_or_none()
    if rule is None:
        rule = Rule(key=payload.rule_key)
        session.add(rule)
        session.flush()

    previous = session.execute(
        select(RuleVersion)
        .where(RuleVersion.rule_id == rule.id)
        .order_by(RuleVersion.version.desc())
        .limit(1)
    ).scalar_one_or_none()
    before = (
        _rule_version_to_audit_dict(previous, rule_key=rule.key) if previous is not None else None
    )
    next_version = (previous.version if previous is not None else 0) + 1

    row = RuleVersion(
        rule_id=rule.id,
        version=next_version,
        scope_kind=payload.scope_kind,
        scope_ref=payload.scope_ref,
        condition=payload.condition,
        severity=payload.severity,
        sla_minutes=payload.sla_minutes,
        pathway=payload.pathway,
        hot=payload.hot,
        emergency_content_key=payload.emergency_content_key,
        authored_by_user_id=actor_user_id,
        effective_from=datetime.datetime.now(datetime.UTC),
    )
    session.add(row)
    session.flush()

    record_audit_event(
        session,
        actor_kind="user" if actor_user_id else "system",
        actor_id=actor_user_id,
        patient_id=payload.scope_ref if payload.scope_kind is RuleScopeKind.PATIENT else None,
        event_type="rule_version.authored",
        subject_table="rule_versions",
        subject_id=row.id,
        before=before,
        after=_rule_version_to_audit_dict(row, rule_key=rule.key),
    )
    return _to_applicable(row, rule_key=rule.key)


def list_rule_summaries(session: Session) -> list[RuleSummaryRead]:
    """One row per distinct rule key, with its latest version and how many
    versions exist — the list view's data source."""
    rules = session.execute(select(Rule)).scalars().all()
    summaries: list[RuleSummaryRead] = []
    for rule in rules:
        versions = list_rule_versions(session, rule.key)
        if not versions:
            continue
        summaries.append(
            RuleSummaryRead(
                rule_key=rule.key, latest_version=versions[0], version_count=len(versions)
            )
        )
    return summaries


def list_rule_versions(session: Session, rule_key: str) -> list[RuleVersionSummary]:
    """Full version history for one rule key, newest first — free because
    ``rule_versions`` is already immutable/append-only."""
    rule = session.execute(select(Rule).where(Rule.key == rule_key)).scalar_one_or_none()
    if rule is None:
        return []
    rows = (
        session.execute(
            select(RuleVersion)
            .where(RuleVersion.rule_id == rule.id)
            .order_by(RuleVersion.version.desc())
        )
        .scalars()
        .all()
    )
    return [
        RuleVersionSummary(
            id=row.id,
            rule_key=rule_key,
            version=row.version,
            scope_kind=row.scope_kind,
            scope_ref=row.scope_ref,
            condition=row.condition,
            severity=row.severity,
            sla_minutes=row.sla_minutes,
            pathway=row.pathway,
            hot=row.hot,
            emergency_content_key=row.emergency_content_key,
            authored_by_user_id=row.authored_by_user_id,
            effective_from=row.effective_from,
            created_at=row.created_at,
        )
        for row in rows
    ]


@dataclass(frozen=True)
class RulePreviewMatch:
    patient_id: uuid.UUID
    patient_name: str
    fact_snapshot: FactSnapshot


@dataclass(frozen=True)
class RulePreviewOutcome:
    candidate_count: int
    matches: list[RulePreviewMatch]


def preview_condition(
    session: Session,
    *,
    conditions: ConditionSet,
    scope_kind: RuleScopeKind,
    scope_ref: uuid.UUID | None,
    now: datetime.datetime,
) -> RulePreviewOutcome:
    """Which currently-active patients this (possibly unsaved) condition would
    match right now. Severity/SLA/pathway/hot don't affect matching, so only
    ``rules_engine.evaluate_condition`` is needed — not the full ``evaluate``.
    """
    condition = condition_from_dict(conditions.to_condition_dict())

    if scope_kind is RuleScopeKind.PATIENT:
        if scope_ref is None:
            raise InvalidRuleVersionError("scope_kind='patient' requires scope_ref")
        candidate_ids = [scope_ref]
    else:
        candidate_ids = active_patient_ids(session)

    matches: list[RulePreviewMatch] = []
    for patient_id in candidate_ids:
        patient = session.get(Patient, patient_id)
        if patient is None:
            continue
        facts = build_fact_snapshot(session, patient_id, now=now)
        if rules_engine.evaluate_condition(condition, facts):
            matches.append(
                RulePreviewMatch(
                    patient_id=patient_id, patient_name=patient.full_name, fact_snapshot=facts
                )
            )
    return RulePreviewOutcome(candidate_count=len(candidate_ids), matches=matches)


def _rule_version_to_audit_dict(row: RuleVersion, *, rule_key: str) -> dict[str, object]:
    return RuleVersionSummary(
        id=row.id,
        rule_key=rule_key,
        version=row.version,
        scope_kind=row.scope_kind,
        scope_ref=row.scope_ref,
        condition=row.condition,
        severity=row.severity,
        sla_minutes=row.sla_minutes,
        pathway=row.pathway,
        hot=row.hot,
        emergency_content_key=row.emergency_content_key,
        authored_by_user_id=row.authored_by_user_id,
        effective_from=row.effective_from,
        created_at=row.created_at,
    ).model_dump(mode="json")


def evaluate_rules(
    session: Session, *, facts: FactSnapshot, now: datetime.datetime
) -> tuple[tuple[rules_engine.Alert, ApplicableRuleVersion], ...]:
    """The live path (ES-03's caller): fetch every rule version in scope for
    ``facts.patient_id`` and run them through the pure engine. Cohort-scoped
    rules are included as candidates; whether they actually match is decided
    by ``rules_engine.evaluate`` from ``facts.cohort_ids`` alone, same as any
    other scope — this module does no cohort-membership lookup of its own.
    """
    rows = (
        session.execute(
            select(RuleVersion, Rule.key)
            .join(Rule, Rule.id == RuleVersion.rule_id)
            .where(
                (RuleVersion.scope_kind == RuleScopeKind.GLOBAL)
                | (
                    (RuleVersion.scope_kind == RuleScopeKind.PATIENT)
                    & (RuleVersion.scope_ref == facts.patient_id)
                )
                | (RuleVersion.scope_kind == RuleScopeKind.COHORT)
            )
        )
        .tuples()
        .all()
    )
    applicable = tuple(_to_applicable(row, rule_key=key) for row, key in rows)
    index = {(a.rule_key, a.engine_version.version): a for a in applicable}

    engine_versions = tuple(a.engine_version for a in applicable)
    alerts = rules_engine.evaluate(facts, engine_versions, now)
    return tuple((alert, index[(alert.rule_id, alert.rule_version)]) for alert in alerts)


def _validate(payload: RuleVersionCreate) -> None:
    wants_ref = payload.scope_kind is not RuleScopeKind.GLOBAL
    has_ref = payload.scope_ref is not None
    if wants_ref != has_ref:
        raise InvalidRuleVersionError(
            f"scope_kind={payload.scope_kind.value!r} requires scope_ref "
            f"{'to be set' if wants_ref else 'to be unset'}"
        )
    if payload.hot != (payload.emergency_content_key is not None):
        raise InvalidRuleVersionError(
            "hot=true requires emergency_content_key; hot=false forbids it (ES-03)"
        )


def _to_applicable(row: RuleVersion, *, rule_key: str) -> ApplicableRuleVersion:
    engine_version = rules_engine.RuleVersion(
        rule_id=rule_key,
        version=row.version,
        effective_from=row.effective_from,
        scope=rules_engine.Scope(
            kind=rules_engine.RuleScopeKind(row.scope_kind.value), ref=row.scope_ref
        ),
        condition=condition_from_dict(row.condition),
        severity=rules_engine.AlertSeverity(row.severity.value),
        sla_minutes=row.sla_minutes,
        pathway=tuple(row.pathway),
        hot=row.hot,
    )
    return ApplicableRuleVersion(
        db_id=row.id,
        rule_key=rule_key,
        emergency_content_key=row.emergency_content_key,
        engine_version=engine_version,
    )
