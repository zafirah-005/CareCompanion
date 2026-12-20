from __future__ import annotations

import math

import pytest

from bakeoff.wer import corpus_wer, normalize


def test_corpus_wer_is_zero_for_a_perfect_match() -> None:
    result = corpus_wer(["good morning"], ["good morning"])
    assert result.wer == 0.0
    assert result.utterance_count == 1


def test_corpus_wer_counts_edits_over_the_whole_corpus_not_per_utterance_average() -> None:
    # utterance 1: 1 word, fully wrong (1 error / 1 ref word)
    # utterance 2: 4 words, fully right (0 errors / 4 ref words)
    # corpus WER = 1/5, not the naive per-utterance average (1.0 + 0.0)/2 = 0.5
    result = corpus_wer(["hi", "how are you today"], ["bye", "how are you today"])
    assert result.wer == pytest.approx(1 / 5)


def test_corpus_wer_on_empty_input_is_nan_not_a_crash() -> None:
    result = corpus_wer([], [])
    assert math.isnan(result.wer)
    assert result.utterance_count == 0


def test_corpus_wer_rejects_mismatched_lengths() -> None:
    with pytest.raises(ValueError, match="same length"):
        corpus_wer(["a", "b"], ["a"])


def test_normalize_strips_devanagari_danda_and_lowercases() -> None:
    # A public corpus (FLEURS) writes sentence-final punctuation as '।'/'॥',
    # which an ASR hypothesis typically won't reproduce — that must not count
    # as a word error.
    assert normalize("आज हवामान चांगले आहे।") == "आज हवामान चांगले आहे"
    assert normalize("Good Morning!") == "good morning"


def test_normalize_collapses_whitespace() -> None:
    assert normalize("  good   morning  ") == "good morning"


def test_corpus_wer_ignores_punctuation_and_case_differences() -> None:
    # Reference has trailing danda + mixed case; hypothesis has neither.
    # These are formatting differences, not recognition errors -> WER 0.
    result = corpus_wer(["Good Morning।"], ["good morning"])
    assert result.wer == 0.0
