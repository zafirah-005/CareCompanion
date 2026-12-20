"""Corpus-level word error rate.

Corpus WER — total edits / total reference words across every utterance in
the group — not an average of per-utterance WER, which over-weights short
utterances. ``jiwer.wer`` computes exactly the corpus form when given lists.

Both sides are normalised first: lower-cased, punctuation stripped, whitespace
collapsed. Otherwise formatting differences that have nothing to do with
recognition accuracy would inflate the score — public corpora such as FLEURS
include Devanagari sentence punctuation ('।', '॥') in their reference
transcripts that an ASR API's hypothesis typically won't emit.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

import jiwer

_WHITESPACE_RE = re.compile(r"\s+")


def _is_punctuation(char: str) -> bool:
    # Unicode general category "P*" (Pc/Pd/Pe/Pf/Pi/Po) covers ASCII
    # punctuation *and* script-specific punctuation like Devanagari danda
    # (U+0964) / double danda (U+0965). Deliberately category-based, not a
    # \w-based regex: \w does not include combining vowel signs (matras, e.g.
    # U+093E, U+0947) — those are essential parts of a Devanagari word, and a
    # \w-only filter would silently strip them, corrupting the text instead
    # of just removing punctuation.
    return unicodedata.category(char).startswith("P")


def normalize(text: str) -> str:
    text = text.lower()
    text = "".join(ch for ch in text if not _is_punctuation(ch))
    text = _WHITESPACE_RE.sub(" ", text)
    return text.strip()


@dataclass(frozen=True)
class WerResult:
    wer: float
    utterance_count: int


def corpus_wer(references: list[str], hypotheses: list[str]) -> WerResult:
    if len(references) != len(hypotheses):
        raise ValueError("references and hypotheses must be the same length")
    if not references:
        return WerResult(wer=float("nan"), utterance_count=0)
    normalized_refs = [normalize(r) for r in references]
    normalized_hyps = [normalize(h) for h in hypotheses]
    return WerResult(
        wer=jiwer.wer(normalized_refs, normalized_hyps), utterance_count=len(references)
    )
