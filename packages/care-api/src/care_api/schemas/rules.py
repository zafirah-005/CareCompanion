"""Rule authoring payload — a clinician-authored rule version.

``RuleVersionCreate``/``condition`` is the low-level, engine-shaped contract
(ES-01..03): the JSON dict ``rules_engine.serialization.condition_from_dict``
reads. It stays exactly as-is because ``services.rules.create_rule_version``
and its existing tests are written against it directly.

The dashboard's rule builder never constructs that dict by hand (CLAUDE.md:
"clinicians never see JSON") — it POSTs ``RuleVersionFormCreate``, whose
``conditions: ConditionSet`` is a flat list of comparisons plus one AND/OR for
the whole rule. ``ConditionSet.to_condition_dict()`` is the one place that
translates the form shape into the engine's condition-tree JSON.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any, Literal

from pydantic import field_validator, model_validator

from care_api.db.enums import AlertSeverity, RuleScopeKind
from care_api.schemas.common import InputModel, ORMModel


class RuleVersionCreate(InputModel):
    rule_key: str
    scope_kind: RuleScopeKind
    scope_ref: uuid.UUID | None = None
    condition: dict[str, Any]
    severity: AlertSeverity
    sla_minutes: int
    pathway: list[str]
    hot: bool = False
    # Required iff hot=true (DB CHECK ck_rule_versions_hot_requires_emergency_content_key).
    emergency_content_key: str | None = None


# --------------------------------------------------------------------------- #
# Form-shaped authoring (3.4: the dashboard rule builder)
# --------------------------------------------------------------------------- #

#: Operators the flat-list form exposes. Matches rules_engine.conditions.ConditionOp
#: by value — mirrored, not imported, same reasoning rules_engine/dialogue_engine
#: already document for CaptureState/SymptomTrend: this schema module must not
#: depend on rules_engine's internal package layout to describe its own wire shape.
ConditionOpLiteral = Literal["eq", "ne", "lt", "lte", "gt", "gte", "in"]

_ORDERING_OPS = {"lt", "lte", "gt", "gte"}


class ConditionRow(InputModel):
    """One clinician-authored comparison row. ``negate`` maps to a ``Not`` wrapper
    around the comparison — offered instead of a full expression tree so a
    clinician can express "NOT worsening" without needing ``ne``/``in`` gymnastics
    for every fact type.
    """

    fact: str
    op: ConditionOpLiteral
    value: int | float | str | bool | list[str]
    negate: bool = False

    @model_validator(mode="after")
    def _ordering_ops_need_numbers(self) -> ConditionRow:
        # Mirrors rules_engine.conditions._compare's own restriction (an ordering
        # op on a non-numeric operand raises InvalidConditionError) — caught here,
        # at the form boundary, as a clean 422 instead of a later evaluation error.
        if self.op in _ORDERING_OPS and not isinstance(self.value, int | float):
            raise ValueError(f"{self.op!r} requires a numeric value, got {self.value!r}")
        if self.op == "in" and not isinstance(self.value, list):
            raise ValueError("'in' requires a list of values")
        return self


class ConditionSet(InputModel):
    """The whole rule's condition, as the clinician built it: a flat list of rows
    joined by a single AND/OR — not a nested group builder (3.4 scope decision).
    """

    join: Literal["all_of", "any_of"]
    rows: list[ConditionRow]

    @field_validator("rows")
    @classmethod
    def _at_least_one_row(cls, rows: list[ConditionRow]) -> list[ConditionRow]:
        if not rows:
            raise ValueError("a rule needs at least one condition")
        return rows

    def to_condition_dict(self) -> dict[str, Any]:
        comparisons: list[dict[str, Any]] = []
        for row in self.rows:
            comparison: dict[str, Any] = {
                "kind": "comparison",
                "fact": row.fact,
                "op": row.op,
                "value": row.value,
            }
            comparisons.append(
                {"kind": "not", "condition": comparison} if row.negate else comparison
            )
        if len(comparisons) == 1:
            return comparisons[0]
        return {"kind": self.join, "conditions": comparisons}


class RuleVersionFormCreate(InputModel):
    """What the dashboard's rule builder actually POSTs. Translated to
    ``RuleVersionCreate`` (``to_service_payload``) before reaching
    ``services.rules.create_rule_version`` — the service layer never sees the
    form shape, only the engine-shaped dict it already validates.
    """

    rule_key: str
    scope_kind: RuleScopeKind
    scope_ref: uuid.UUID | None = None
    conditions: ConditionSet
    severity: AlertSeverity
    sla_minutes: int
    pathway: list[str]
    hot: bool = False
    emergency_content_key: str | None = None

    @field_validator("scope_kind")
    @classmethod
    def _cohort_not_supported(cls, scope_kind: RuleScopeKind) -> RuleScopeKind:
        # 3.4 scope decision: no cohort-membership table exists anywhere in the
        # schema yet, so the rule builder does not offer a scope it can't preview
        # or evaluate meaningfully. RuleVersionCreate (the lower-level contract)
        # still allows it for whenever cohort membership is built.
        if scope_kind is RuleScopeKind.COHORT:
            raise ValueError("cohort scope isn't supported by the rule builder yet")
        return scope_kind

    def to_service_payload(self) -> RuleVersionCreate:
        return RuleVersionCreate(
            rule_key=self.rule_key,
            scope_kind=self.scope_kind,
            scope_ref=self.scope_ref,
            condition=self.conditions.to_condition_dict(),
            severity=self.severity,
            sla_minutes=self.sla_minutes,
            pathway=self.pathway,
            hot=self.hot,
            emergency_content_key=self.emergency_content_key,
        )


class RulePreviewRequest(InputModel):
    """Preview a condition before saving it — same flat-form shape, no severity/
    SLA/pathway/hot, since those don't affect which patients match."""

    scope_kind: RuleScopeKind
    scope_ref: uuid.UUID | None = None
    conditions: ConditionSet

    @field_validator("scope_kind")
    @classmethod
    def _cohort_not_supported(cls, scope_kind: RuleScopeKind) -> RuleScopeKind:
        if scope_kind is RuleScopeKind.COHORT:
            raise ValueError("cohort scope isn't supported by the rule builder yet")
        return scope_kind


# --------------------------------------------------------------------------- #
# Read shapes — list / version history / preview results
# --------------------------------------------------------------------------- #


class RuleVersionSummary(ORMModel):
    """One ``rule_versions`` row, with the human-readable ``rule_key`` joined in
    (the row itself only has ``rule_id``) — what the list/history/audit-dump
    endpoints return. Built explicitly in services.rules, not via
    ``from_attributes``, since ``rule_key`` isn't a column on the row.
    """

    id: uuid.UUID
    rule_key: str
    version: int
    scope_kind: RuleScopeKind
    scope_ref: uuid.UUID | None
    condition: dict[str, Any]
    severity: AlertSeverity
    sla_minutes: int
    pathway: list[str]
    hot: bool
    emergency_content_key: str | None
    authored_by_user_id: uuid.UUID | None
    effective_from: datetime.datetime
    created_at: datetime.datetime


class RuleSummaryRead(ORMModel):
    rule_key: str
    latest_version: RuleVersionSummary
    version_count: int


class FactCatalogEntry(ORMModel):
    path: str
    label: str
    #: What kind of value/operators this fact supports, so the form can offer
    #: only valid operators and the right input widget.
    value_kind: Literal["number", "capture_state", "trend", "bool"]
    group: Literal["symptoms", "vitals", "adherence", "contact", "progress"]
    #: True for progress.* today: reporting (Care Progress scoring) isn't built
    #: yet, so a rule can reference these facts but preview will never match them.
    available: bool = True


class FactCatalog(ORMModel):
    entries: list[FactCatalogEntry]


class PatientPreviewMatch(ORMModel):
    patient_id: uuid.UUID
    patient_name: str
    fact_snapshot: dict[str, Any]


class RulePreviewResult(ORMModel):
    candidate_count: int
    matches: list[PatientPreviewMatch]
