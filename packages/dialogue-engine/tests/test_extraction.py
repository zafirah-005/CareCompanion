from __future__ import annotations

import pytest

from dialogue_engine.extraction import (
    ClinicalQuestionRaised,
    Extracted,
    FakeSlotExtractor,
    LanguageSwitchRequested,
    NotUnderstood,
    Refused,
)
from dialogue_engine.graph import Node
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.validators import non_empty_text

_NODE = Node(
    id="wellbeing",
    slot="wellbeing",
    validator=non_empty_text(),
    prompt_key="checkin.wellbeing",
    max_reasks=2,
    next_node_id=None,
)


def test_returns_scripted_results_in_order() -> None:
    extractor = FakeSlotExtractor([Extracted(value="fine"), NotUnderstood(), Refused()])

    assert extractor.extract(
        utterance="I'm fine", node=_NODE, language=SupportedLanguage.ENGLISH
    ) == Extracted(value="fine")
    assert (
        extractor.extract(utterance="huh?", node=_NODE, language=SupportedLanguage.ENGLISH)
        == NotUnderstood()
    )
    assert (
        extractor.extract(utterance="not saying", node=_NODE, language=SupportedLanguage.ENGLISH)
        == Refused()
    )


def test_raises_when_the_script_runs_out() -> None:
    extractor = FakeSlotExtractor([Extracted(value="fine")])
    extractor.extract(utterance="I'm fine", node=_NODE, language=SupportedLanguage.ENGLISH)

    with pytest.raises(AssertionError, match="ran out of scripted results"):
        extractor.extract(utterance="anything", node=_NODE, language=SupportedLanguage.ENGLISH)


def test_records_every_call_as_utterance_node_id_and_language() -> None:
    extractor = FakeSlotExtractor([Extracted(value="fine"), Refused()])

    extractor.extract(utterance="I'm fine", node=_NODE, language=SupportedLanguage.ENGLISH)
    extractor.extract(utterance="skip", node=_NODE, language=SupportedLanguage.MARATHI)

    assert extractor.calls == [
        ("I'm fine", "wellbeing", SupportedLanguage.ENGLISH),
        ("skip", "wellbeing", SupportedLanguage.MARATHI),
    ]


def test_language_switch_requested_carries_the_requested_language() -> None:
    assert LanguageSwitchRequested(language=SupportedLanguage.HINDI) == LanguageSwitchRequested(
        language=SupportedLanguage.HINDI
    )
    assert LanguageSwitchRequested(language=SupportedLanguage.HINDI) != LanguageSwitchRequested(
        language=SupportedLanguage.MARATHI
    )


def test_clinical_question_raised_carries_the_verbatim_question() -> None:
    assert ClinicalQuestionRaised(
        question_verbatim="how many should I take?"
    ) == ClinicalQuestionRaised(question_verbatim="how many should I take?")
    assert ClinicalQuestionRaised(question_verbatim="how many?") != ClinicalQuestionRaised(
        question_verbatim="is this normal?"
    )
