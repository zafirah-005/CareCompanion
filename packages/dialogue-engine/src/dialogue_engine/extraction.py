"""The one seam an LLM is allowed to touch in this package: pulling a slot value
out of what the patient said. Layer 1 (Understanding) only — it never decides
what happens next, that's ``engine.advance``'s job entirely.

``SlotExtractor`` is a ``Protocol`` (same pattern as
``providers.asr.ASRProvider``) so the engine is testable without a model:
``FakeSlotExtractor`` is the only implementation this phase ships.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from dialogue_engine.graph import Node
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.validators import SlotValue


@dataclass(frozen=True)
class Extracted:
    """The extractor found a value — still subject to the node's validator."""

    value: SlotValue


@dataclass(frozen=True)
class Refused:
    """The patient explicitly declined to answer — a definitive result, not a
    failure; ``advance`` never re-asks after this."""


@dataclass(frozen=True)
class NotUnderstood:
    """Nothing usable could be extracted. Subject to the same re-ask policy as a
    validation failure — never treated as a value."""


@dataclass(frozen=True)
class LanguageSwitchRequested:
    """The extractor recognised the utterance as a request to continue in a
    different supported language, not an answer to the current node (CV-11).

    ``language`` is always one dialogue-engine actually supports — an extractor
    that suspects a switch but can't pin down which of mr/hi/en was meant
    returns :class:`NotUnderstood` instead. The never-guess rule applies to the
    language choice itself exactly as it does to any other slot value.
    """

    language: SupportedLanguage


@dataclass(frozen=True)
class ClinicalQuestionRaised:
    """The extractor recognised the utterance as a dosage, diagnosis, prognosis
    or treatment-change question — not an answer to the current node (MD-07).

    This can arise on ANY node in ANY flow, exactly as :class:`LanguageSwitchRequested`
    can — hence living here in core extraction, not a medication-specific
    module. ``advance`` never resolves it to words itself; it only flags the
    turn so the caller can invoke content-service's fixed-response-plus-
    clinician-routing path (Layer 2) separately, keeping this package's own
    handling of it a pure, model-free state transition.
    """

    question_verbatim: str


ExtractionResult = (
    Extracted | Refused | NotUnderstood | LanguageSwitchRequested | ClinicalQuestionRaised
)


class SlotExtractor(Protocol):
    def extract(
        self, *, utterance: str, node: Node, language: SupportedLanguage
    ) -> ExtractionResult: ...  # pragma: no cover - Protocol stub body, never executed


class FakeSlotExtractor:
    """Test double: returns one pre-scripted :class:`ExtractionResult` per call,
    in order, and records every ``(utterance, node_id, language)`` it was asked
    about so a test can assert exactly what the engine handed it.
    """

    def __init__(self, results: Sequence[ExtractionResult]) -> None:
        self._results = list(results)
        self._calls: list[tuple[str, str, SupportedLanguage]] = []

    def extract(
        self, *, utterance: str, node: Node, language: SupportedLanguage
    ) -> ExtractionResult:
        self._calls.append((utterance, node.id, language))
        if not self._results:
            raise AssertionError("FakeSlotExtractor ran out of scripted results")
        return self._results.pop(0)

    @property
    def calls(self) -> list[tuple[str, str, SupportedLanguage]]:
        return list(self._calls)
