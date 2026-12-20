from __future__ import annotations

import datetime
import uuid

import pytest

from rules_engine.facts import (
    AdherenceFact,
    CaptureState,
    ContactFact,
    FactSnapshot,
    ProgressFact,
    SymptomFact,
    SymptomTrend,
    UnknownFactPathError,
    VitalFact,
    WindowedVital,
)

_PATIENT = uuid.uuid4()
_NOW = datetime.datetime(2026, 9, 9, tzinfo=datetime.UTC)


def _snapshot() -> FactSnapshot:
    return FactSnapshot(
        patient_id=_PATIENT,
        cohort_ids=frozenset(),
        as_of=_NOW,
        symptoms={
            "breathlessness": SymptomFact(
                capture=CaptureState.VALUE,
                severity=6,
                trend=SymptomTrend.WORSENED,
                worsening_day_count=2,
            )
        },
        vitals={
            "spo2": VitalFact(
                capture=CaptureState.VALUE,
                latest_value=91.0,
                window=WindowedVital(min=88.0, max=95.0, avg=91.5, count=3),
            )
        },
        adherence=AdherenceFact(taken_streak_days=5, missed_count_7d=1, missed_count_30d=2),
        contact=ContactFact(consecutive_failures=1),
        progress=ProgressFact(latest_score=0.7, trend_7d=-0.1, trend_30d=0.05),
    )


def test_defaults_are_empty_not_guessed() -> None:
    snapshot = FactSnapshot(patient_id=_PATIENT, cohort_ids=frozenset(), as_of=_NOW)
    assert snapshot.symptoms == {}
    assert snapshot.vitals == {}
    assert snapshot.adherence == AdherenceFact(0, 0, 0)
    assert snapshot.contact == ContactFact(0)
    assert snapshot.progress == ProgressFact(None, None, None)


@pytest.mark.parametrize(
    "path,expected",
    [
        ("symptoms.breathlessness.capture", CaptureState.VALUE),
        ("symptoms.breathlessness.severity", 6),
        ("symptoms.breathlessness.trend", SymptomTrend.WORSENED),
        ("symptoms.breathlessness.worsening_day_count", 2),
        ("vitals.spo2.capture", CaptureState.VALUE),
        ("vitals.spo2.latest_value", 91.0),
        ("vitals.spo2.window_min", 88.0),
        ("vitals.spo2.window_max", 95.0),
        ("vitals.spo2.window_avg", 91.5),
        ("vitals.spo2.window_count", 3),
        ("adherence.taken_streak_days", 5),
        ("adherence.missed_count_7d", 1),
        ("adherence.missed_count_30d", 2),
        ("contact.consecutive_failures", 1),
        ("progress.latest_score", 0.7),
        ("progress.trend_7d", -0.1),
        ("progress.trend_30d", 0.05),
    ],
)
def test_resolve_known_fact(path: str, expected: object) -> None:
    assert _snapshot().resolve(path) == expected


@pytest.mark.parametrize(
    "path,expected",
    [
        ("symptoms.fever.capture", CaptureState.NOT_CAPTURED),
        ("symptoms.fever.severity", None),
        ("symptoms.fever.trend", None),
        ("symptoms.fever.worsening_day_count", 0),
        ("vitals.hr.capture", CaptureState.NOT_CAPTURED),
        ("vitals.hr.latest_value", None),
        ("vitals.hr.window_min", None),
        ("vitals.hr.window_max", None),
        ("vitals.hr.window_avg", None),
        ("vitals.hr.window_count", 0),
    ],
)
def test_resolve_key_never_recorded_is_honest_not_captured(path: str, expected: object) -> None:
    assert _snapshot().resolve(path) == expected


def test_resolve_unknown_path_raises() -> None:
    with pytest.raises(UnknownFactPathError):
        _snapshot().resolve("vitals.spo2.unit")


def test_resolve_malformed_path_raises() -> None:
    with pytest.raises(UnknownFactPathError):
        _snapshot().resolve("nonsense")
