"""Loads golden-transcript fixtures: one JSON file per (language, utterance)
pair, with the expected normalisation/switch outcome. See
``test_golden_transcripts.py`` for the runner that replays them.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from dialogue_engine.language import SupportedLanguage

VALID_FUNCTIONS = frozenset(
    {"quantity", "time_of_day", "language_switch", "defer_request", "out_of_domain_smoke"}
)
VALID_OUTCOMES = frozenset({"value", "not_understood", "switch"})


class GoldenFixtureError(Exception):
    """A fixture file is missing a required field or names an unknown
    function/outcome — a broken fixture, never silently skipped."""


@dataclass(frozen=True)
class GoldenCase:
    id: str
    function: str
    language: SupportedLanguage
    utterance: str
    expected_outcome: str
    #: Present only when expected_outcome is "value" (an int/str normalised
    #: value) or "switch" (the language code switched to).
    expected_value: int | str | None
    source_path: Path


def discover_golden_cases(fixtures_dir: Path) -> list[GoldenCase]:
    """Every ``*.json`` fixture under ``fixtures_dir``, recursively, sorted by
    path so test IDs and failure output are stable across runs and platforms.
    """
    cases = [_load_case(path) for path in sorted(fixtures_dir.rglob("*.json"))]
    return cases


def _load_case(path: Path) -> GoldenCase:
    raw = json.loads(path.read_text(encoding="utf-8"))

    function = raw["function"]
    if function not in VALID_FUNCTIONS:
        raise GoldenFixtureError(f"{path}: unknown function {function!r}")

    expected = raw["expected"]
    outcome = expected["outcome"]
    if outcome not in VALID_OUTCOMES:
        raise GoldenFixtureError(f"{path}: unknown expected outcome {outcome!r}")

    return GoldenCase(
        id=raw["id"],
        function=function,
        language=SupportedLanguage(raw["language"]),
        utterance=raw["utterance"],
        expected_outcome=outcome,
        expected_value=expected.get("value"),
        source_path=path,
    )
