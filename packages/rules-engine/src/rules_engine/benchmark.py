"""A runnable benchmark for the draft rule pack.

    uv run python -m rules_engine.benchmark            # table + "N/M passed"
    uv run python -m rules_engine.benchmark --reasons  # also say why each alert fired
    uv run python -m rules_engine.benchmark --cases my_cases.json

Each case is a set of patient answers and the highest alert severity the pack
should raise for them (or ``none``). Every case goes through the pure
``rules_engine.evaluate`` only: no phone call, no language model, no database,
no network and no clock (the time is fixed). Exits 1 if any case fails.

This checks that the rules do what they say. It does not validate the clinical
thresholds: the whole pack is **draft, needs clinician sign-off**.
"""

from __future__ import annotations

import argparse
import datetime
import json
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rules_engine.alerts import Alert
from rules_engine.draft_pack import DRAFT_RULES
from rules_engine.engine import evaluate
from rules_engine.explain import explain_alert
from rules_engine.facts import (
    AdherenceFact,
    CaptureState,
    FactSnapshot,
    SymptomFact,
    SymptomTrend,
    VitalFact,
    WindowedVital,
)
from rules_engine.rules import AlertSeverity, RuleScopeKind, RuleVersion, Scope
from rules_engine.serialization import condition_from_dict

CASES_FILE = Path(__file__).with_name("benchmark_cases.json")

#: A fixed time and patient: the engine takes both as parameters, so the same
#: cases give the same answer on any day.
_NOW = datetime.datetime(2026, 1, 1, 9, 0, tzinfo=datetime.UTC)
_PATIENT_ID = uuid.UUID("00000000-0000-0000-0000-00000000be9c")

_RANK = {
    AlertSeverity.CRITICAL: 3,
    AlertSeverity.HIGH: 2,
    AlertSeverity.MEDIUM: 1,
    AlertSeverity.INFO: 0,
}
_EXPECTED_CHOICES = ("none", *(severity.value for severity in AlertSeverity))


@dataclass(frozen=True)
class Case:
    id: str
    what: str
    answers: Mapping[str, Any]
    expected: str


@dataclass(frozen=True)
class Result:
    case: Case
    actual: str
    fired: tuple[str, ...]
    reasons: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return self.actual == self.case.expected


def load_cases(path: Path = CASES_FILE) -> list[Case]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    cases = [Case(c["id"], c["what"], c["answers"], c["expected"]) for c in raw["cases"]]
    for case in cases:
        if case.expected not in _EXPECTED_CHOICES:
            raise ValueError(f"case {case.id!r}: expected must be one of {_EXPECTED_CHOICES}")
    return cases


def _facts(answers: Mapping[str, Any]) -> FactSnapshot:
    worse_calls: Mapping[str, int] = answers.get("worse_calls", {})
    symptoms: dict[str, SymptomFact] = {}
    for name, answer in answers.get("symptoms", {}).items():
        worse = worse_calls.get(name, 0)
        trend = SymptomTrend.WORSENED if worse else SymptomTrend.UNCHANGED
        if isinstance(answer, int):
            symptoms[name] = SymptomFact(CaptureState.VALUE, answer, trend, worse)
        else:  # "refused" / "not_captured": no number, never guessed
            symptoms[name] = SymptomFact(CaptureState(answer), None, SymptomTrend.UNKNOWN, 0)
    vitals = {
        name: VitalFact(CaptureState.VALUE, float(value), WindowedVital(None, None, None, 0))
        for name, value in answers.get("vitals", {}).items()
    }
    missed = int(answers.get("missed_doses_7d", 0))
    return FactSnapshot(
        patient_id=_PATIENT_ID,
        cohort_ids=frozenset(),
        as_of=_NOW,
        symptoms=symptoms,
        vitals=vitals,
        adherence=AdherenceFact(
            taken_streak_days=0, missed_count_7d=missed, missed_count_30d=missed
        ),
    )


def _rule_versions() -> tuple[RuleVersion, ...]:
    return tuple(
        RuleVersion(
            rule_id=spec.rule_key,
            version=1,
            effective_from=_NOW - datetime.timedelta(days=1),
            scope=Scope(RuleScopeKind.GLOBAL, None),
            condition=condition_from_dict(spec.condition),
            severity=AlertSeverity(spec.severity),
            sla_minutes=spec.sla_minutes,
            pathway=spec.pathway,
            hot=False,
        )
        for spec in DRAFT_RULES
    )


def _reason(alert: Alert) -> str:
    spec = next(s for s in DRAFT_RULES if s.rule_key == alert.rule_id)
    snapshot = _snapshot_json(alert.fact_snapshot)
    return f"{alert.rule_id}: " + explain_alert(
        rule_key=spec.rule_key, condition=spec.condition, fact_snapshot=snapshot
    )


def _snapshot_json(facts: FactSnapshot) -> dict[str, object]:
    """Just enough of the frozen snapshot for a reason to quote what was reported."""
    return {
        "symptoms": {
            name: {"severity": s.severity, "worsening_day_count": s.worsening_day_count}
            for name, s in facts.symptoms.items()
        },
        "vitals": {name: {"latest_value": v.latest_value} for name, v in facts.vitals.items()},
        "adherence": {"missed_count_7d": facts.adherence.missed_count_7d},
    }


def run_case(case: Case, rules: Sequence[RuleVersion]) -> Result:
    alerts = evaluate(_facts(case.answers), rules, _NOW)
    highest = max(alerts, key=lambda a: _RANK[a.severity], default=None)
    return Result(
        case=case,
        actual=highest.severity.value if highest else "none",
        fired=tuple(a.rule_id for a in alerts),
        reasons=tuple(_reason(a) for a in alerts),
    )


def run_benchmark(cases: Sequence[Case]) -> list[Result]:
    rules = _rule_versions()
    return [run_case(case, rules) for case in cases]


def format_report(results: Sequence[Result], *, show_reasons: bool = False) -> str:
    width = max(len(r.case.id) for r in results)
    lines = [
        f"{'CASE':<{width}}  {'EXPECTED':<8}  {'ACTUAL':<8}  RESULT  RULES FIRED",
    ]
    for r in results:
        verdict = "PASS" if r.passed else "FAIL"
        fired = ", ".join(r.fired) or "-"
        lines.append(
            f"{r.case.id:<{width}}  {r.case.expected:<8}  {r.actual:<8}  {verdict:<6}  {fired}"
        )
        if show_reasons:
            lines.extend(f"{'':<{width}}    {reason}" for reason in r.reasons)
    passed = sum(r.passed for r in results)
    lines.append("")
    lines.append(f"{passed}/{len(results)} passed  (draft rules, need clinician sign-off)")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rules_engine.benchmark", description=__doc__)
    parser.add_argument("--cases", type=Path, default=CASES_FILE, help="a cases file to run")
    parser.add_argument("--reasons", action="store_true", help="say why each alert fired")
    args = parser.parse_args(argv)

    results = run_benchmark(load_cases(args.cases))
    print(format_report(results, show_reasons=args.reasons))
    return 0 if all(r.passed for r in results) else 1


if __name__ == "__main__":  # pragma: no cover - exercised via `python -m`
    raise SystemExit(main())
