"""3.4: the clinician-facing rule builder's HTTP surface.

Clinicians never see JSON (CLAUDE.md) — ``POST /rules/versions`` and
``POST /rules/preview`` both accept the flat-form shape
(``RuleVersionFormCreate``/``RulePreviewRequest``) and translate to the
engine-shaped condition dict at this boundary, not in the dashboard.
"""

from __future__ import annotations

import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from care_api.api.deps import ActorContext, get_actor_context, get_session
from care_api.schemas.rules import (
    FactCatalog,
    PatientPreviewMatch,
    RulePreviewRequest,
    RulePreviewResult,
    RuleSummaryRead,
    RuleVersionFormCreate,
    RuleVersionSummary,
)
from care_api.services.fact_catalog import build_fact_catalog
from care_api.services.fact_snapshot import fact_snapshot_to_json
from care_api.services.rules import (
    create_rule_version,
    list_rule_summaries,
    list_rule_versions,
    preview_condition,
)

router = APIRouter(tags=["rules"])


@router.get("/rules", response_model=list[RuleSummaryRead])
def get_rules(session: Annotated[Session, Depends(get_session)]) -> list[RuleSummaryRead]:
    return list_rule_summaries(session)


@router.get("/rules/{rule_key}/versions", response_model=list[RuleVersionSummary])
def get_rule_versions(
    rule_key: str, session: Annotated[Session, Depends(get_session)]
) -> list[RuleVersionSummary]:
    return list_rule_versions(session, rule_key)


@router.get("/rules/fact-catalog", response_model=FactCatalog)
def get_fact_catalog(session: Annotated[Session, Depends(get_session)]) -> FactCatalog:
    return build_fact_catalog(session)


@router.post(
    "/rules/versions", response_model=RuleVersionSummary, status_code=status.HTTP_201_CREATED
)
def post_rule_version(
    payload: RuleVersionFormCreate,
    session: Annotated[Session, Depends(get_session)],
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> RuleVersionSummary:
    applicable = create_rule_version(
        session, payload.to_service_payload(), actor_user_id=actor.user_id
    )
    versions = list_rule_versions(session, applicable.rule_key)
    return next(v for v in versions if v.id == applicable.db_id)


@router.post("/rules/preview", response_model=RulePreviewResult)
def post_rule_preview(
    payload: RulePreviewRequest,
    session: Annotated[Session, Depends(get_session)],
    # DB-05: preview_condition reads `patients` (active_patient_ids,
    # build_fact_snapshot) — RLS-scoped, despite this route not writing
    # anything. Without get_actor_context here it would silently preview
    # against zero candidates instead of erroring.
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> RulePreviewResult:
    now = datetime.datetime.now(datetime.UTC)
    outcome = preview_condition(
        session,
        conditions=payload.conditions,
        scope_kind=payload.scope_kind,
        scope_ref=payload.scope_ref,
        now=now,
    )
    return RulePreviewResult(
        candidate_count=outcome.candidate_count,
        matches=[
            PatientPreviewMatch(
                patient_id=m.patient_id,
                patient_name=m.patient_name,
                fact_snapshot=fact_snapshot_to_json(m.fact_snapshot),
            )
            for m in outcome.matches
        ],
    )
