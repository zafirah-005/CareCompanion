"""CV-13: the golden-transcript test harness — a corpus of (language,
utterance) pairs with expected normalisation/switch outcomes, replayed here
with no ASR/LLM call. This is the "replayed in CI without placing a call"
contract: every case is text-in/value-out against
``dialogue_engine.normalise``'s pure functions.

Two kinds of fixture:

* ``fixtures/mr|hi|en/*.json`` — hand-authored starter cases covering
  docs/architecture.md's own examples ("do goli", "sakali") plus a few
  negatives. Marked illustrative in each fixture's ``note`` field: this is
  scaffolding, not a clinically/linguistically reviewed corpus. Reaching the
  real "at least 30 utterances per language including code-mix cases" bar is a
  content-authoring task for a native speaker with product/clinical input, not
  an engineering one.
* ``fixtures/fleurs_smoke/*.json`` — the reference transcripts from the FLEURS
  Marathi clips in scripts/bakeoff/samples/mr, copied as text only (never the
  audio — this harness is text-in/value-out, and scripts/bakeoff stays a
  standalone, non-workspace, non-CI project). These are generic news-style
  dictation with no medication/symptom/quantity/code-mix content, so they
  prove something different from the hand-authored cases: normalisation
  degrades gracefully on realistic Marathi text, never returning a spurious
  match.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dialogue_engine.normalise import (
    Recognised,
    Unrecognised,
    detect_defer_request,
    detect_language_switch,
    normalise_quantity,
    normalise_time_of_day,
)
from golden.loader import GoldenCase, discover_golden_cases

_FIXTURES_DIR = Path(__file__).parent / "fixtures"
_CASES = discover_golden_cases(_FIXTURES_DIR)


@pytest.mark.parametrize("case", _CASES, ids=[case.id for case in _CASES])
def test_golden_transcript_normalises_as_expected(case: GoldenCase) -> None:
    if case.function == "quantity":
        _assert_normalise_result(case, normalise_quantity(case.utterance, language=case.language))
    elif case.function == "time_of_day":
        _assert_normalise_result(
            case, normalise_time_of_day(case.utterance, language=case.language)
        )
    elif case.function == "language_switch":
        _assert_switch_result(case, detect_language_switch(case.utterance, language=case.language))
    elif case.function == "defer_request":
        _assert_defer_result(case, detect_defer_request(case.utterance, language=case.language))
    elif case.function == "out_of_domain_smoke":
        _assert_out_of_domain(case)
    else:  # pragma: no cover - discover_golden_cases already rejects this
        raise AssertionError(f"unhandled function {case.function!r}")


def _assert_normalise_result(case: GoldenCase, result: Recognised | Unrecognised) -> None:
    if case.expected_outcome == "value":
        assert case.expected_value is not None, f"{case.source_path}: 'value' outcome needs one"
        assert result == Recognised(value=case.expected_value)
    else:
        assert result == Unrecognised()


def _assert_switch_result(case: GoldenCase, switched: object) -> None:
    if case.expected_outcome == "switch":
        assert switched is not None
        assert switched == case.expected_value
    else:
        assert switched is None


def _assert_defer_result(case: GoldenCase, detected: bool) -> None:
    if case.expected_outcome == "value":
        assert detected is bool(case.expected_value)
    else:
        assert detected is False


def _assert_out_of_domain(case: GoldenCase) -> None:
    # Realistic out-of-vocabulary text must never produce a spurious match in
    # any of the four normalisation/switch/defer functions — never guessed,
    # never partial.
    assert normalise_quantity(case.utterance, language=case.language) == Unrecognised()
    assert normalise_time_of_day(case.utterance, language=case.language) == Unrecognised()
    assert detect_language_switch(case.utterance, language=case.language) is None
    assert detect_defer_request(case.utterance, language=case.language) is False


def test_the_fixture_corpus_is_non_empty() -> None:
    assert len(_CASES) > 0


def test_every_illustrative_starter_fixture_is_marked_as_such() -> None:
    """Guards against a starter fixture quietly losing its "not reviewed"
    marker — the corpus must stay honest about what it is until a native
    speaker/clinician has actually reviewed it."""
    starter_cases = [case for case in _CASES if case.source_path.parent.name != "fleurs_smoke"]
    assert starter_cases, "expected at least one hand-authored starter fixture"
    for case in starter_cases:
        raw = json.loads(case.source_path.read_text(encoding="utf-8"))
        assert "note" in raw, f"{case.source_path} is missing its illustrative-only note"
