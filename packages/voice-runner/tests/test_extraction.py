"""HeuristicSlotExtractor: no DB, no pipeline — a plain SlotExtractor.extract()
call per case, same style as dialogue-engine's own test_extraction.py."""

from __future__ import annotations

from dialogue_engine.extraction import (
    ClinicalQuestionRaised,
    Extracted,
    LanguageSwitchRequested,
    NotUnderstood,
    Refused,
)
from dialogue_engine.graph import NodeSpec, build_graph
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.validators import integer_range, non_empty_text, yes_no
from voice_runner.extraction import HeuristicSlotExtractor

_TEXT_NODE = build_graph(
    [NodeSpec(id="q", slot="q", validator=non_empty_text(), prompt_key="k")],
    activated_components=frozenset(),
).nodes["q"]

_SEVERITY_NODE = build_graph(
    [NodeSpec(id="q", slot="q", validator=integer_range(minimum=0, maximum=10), prompt_key="k")],
    activated_components=frozenset(),
).nodes["q"]

_YES_NO_NODE = build_graph(
    [NodeSpec(id="q", slot="q", validator=yes_no(), prompt_key="k")],
    activated_components=frozenset(),
).nodes["q"]

_MR = SupportedLanguage.MARATHI


def _extract(
    text: str, *, node=_TEXT_NODE, language: SupportedLanguage = SupportedLanguage.ENGLISH
):
    return HeuristicSlotExtractor().extract(utterance=text, node=node, language=language)


def test_empty_utterance_is_not_understood() -> None:
    assert _extract("   ") == NotUnderstood()


def test_a_refusal_phrase_is_refused() -> None:
    assert _extract("I'd rather not say") == Refused()


def test_a_language_switch_phrase_is_recognised() -> None:
    result = _extract("switch to english", language=SupportedLanguage.HINDI)
    assert result == LanguageSwitchRequested(language=SupportedLanguage.ENGLISH)


def test_a_dosage_question_is_flagged_as_clinical() -> None:
    result = _extract("how many tablets should i take today")
    assert isinstance(result, ClinicalQuestionRaised)
    assert result.question_verbatim == "how many tablets should i take today"


def test_a_digit_string_is_extracted_as_an_int() -> None:
    assert _extract("7", node=_SEVERITY_NODE) == Extracted(value=7)


def test_a_number_word_is_extracted_as_an_int() -> None:
    assert _extract("seven", node=_SEVERITY_NODE) == Extracted(value=7)


def test_free_text_falls_back_to_the_raw_trimmed_string() -> None:
    assert _extract("  I am feeling okay  ") == Extracted(value="I am feeling okay")


# --- Marathi/Hindi numbers and yes, from the transcripts of the 2026-09-21 test calls ---


def test_marathi_zero_from_a_real_transcript() -> None:
    assert _extract("शून्य.", node=_SEVERITY_NODE, language=_MR) == Extracted(value=0)


def test_repeated_number_word_from_a_real_transcript() -> None:
    assert _extract("तीन तीन", node=_SEVERITY_NODE, language=_MR) == Extracted(value=3)


def test_marathi_ten_from_a_real_transcript() -> None:
    assert _extract("दहा.", node=_SEVERITY_NODE, language=_MR) == Extracted(value=10)


def test_language_name_plus_yes_confirms_the_current_language() -> None:
    assert _extract("मराठी हो.", node=_YES_NO_NODE, language=_MR) == Extracted(value=True)


def test_repeated_yes_from_a_real_transcript() -> None:
    assert _extract("हो हो.", node=_YES_NO_NODE, language=_MR) == Extracted(value=True)


def test_every_marathi_and_hindi_number_word_maps_to_its_value() -> None:
    words = {
        "शून्य": 0, "एक": 1, "दोन": 2, "दो": 2, "तीन": 3, "चार": 4, "पाच": 5, "पांच": 5,
        "पाँच": 5, "सहा": 6, "छह": 6, "छः": 6, "छे": 6, "सात": 7, "आठ": 8, "नऊ": 9,
        "नौ": 9, "दहा": 10, "दस": 10,
    }  # fmt: skip
    for word, value in words.items():
        assert _extract(word, node=_SEVERITY_NODE, language=_MR) == Extracted(value=value), word


def test_devanagari_digits_are_extracted_as_ints() -> None:
    assert _extract("७", node=_SEVERITY_NODE, language=_MR) == Extracted(value=7)
    assert _extract("१०", node=_SEVERITY_NODE, language=_MR) == Extracted(value=10)


def test_a_non_decimal_digit_character_is_not_a_number_and_does_not_crash() -> None:
    assert _extract("²", node=_SEVERITY_NODE, language=_MR) == Extracted(value="²")


def test_two_different_numbers_are_not_one_answer() -> None:
    result = _extract("एक दोन", node=_SEVERITY_NODE, language=_MR)
    assert result == Extracted(value="एक दोन")


def test_a_single_number_in_a_short_sentence_is_taken_on_a_severity_node() -> None:
    # From a real call: speech recognition heard it right, the old parser refused.
    assert _extract("अरे तीन रे गधे तीन", node=_SEVERITY_NODE, language=_MR) == Extracted(value=3)
    assert _extract("मला शून्य वेदना", node=_SEVERITY_NODE, language=_MR) == Extracted(value=0)
    assert _extract("it is about seven I think", node=_SEVERITY_NODE) == Extracted(value=7)


def test_a_number_in_a_sentence_is_never_taken_on_a_free_text_or_yes_no_node() -> None:
    text = "अरे तीन रे गधे तीन"
    assert _extract(text, node=_TEXT_NODE) == Extracted(value=text)
    assert _extract("I am fine five", node=_YES_NO_NODE) == Extracted(value="I am fine five")


def test_sentence_numbers_are_refused_when_they_may_not_be_a_severity() -> None:
    cases = [
        "three days now",  # a duration
        "तीन दिन से दर्द है",  # a duration (hi)
        "7 out of 10",  # a fraction
        "two times today",  # a frequency
        "one two",  # two numbers
        "एक दम ठीक",  # "एक" is also just a word: "perfectly fine"
        "no one is here",  # "one" inside ordinary English
        "i have been feeling this for a really long time now and it is five",  # a story
    ]
    for text in cases:
        assert _extract(text, node=_SEVERITY_NODE, language=_MR) == Extracted(value=text), text


def test_an_ambiguous_number_word_still_works_as_a_bare_answer() -> None:
    assert _extract("एक", node=_SEVERITY_NODE, language=_MR) == Extracted(value=1)
    assert _extract("one", node=_SEVERITY_NODE) == Extracted(value=1)


def test_an_explicit_no_symptom_phrase_is_zero_on_a_severity_node() -> None:
    # From a real call: "नहीं हो रही दिक्कत" = "no trouble" was recorded not_captured.
    for text in ("नहीं हो रही दिक्कत।", "कोई दिक्कत नहीं", "no pain", "No problem.", "त्रास नाही"):
        assert _extract(text, node=_SEVERITY_NODE, language=_MR) == Extracted(value=0), text


def test_a_bare_no_is_not_a_zero_and_a_phrase_with_a_number_defers_to_the_number() -> None:
    for text in ("नहीं", "नाही", "no", "not really"):
        assert _extract(text, node=_SEVERITY_NODE, language=_MR) == Extracted(value=text), text
    assert _extract("no pain but breathing is four", node=_SEVERITY_NODE) == Extracted(value=4)


def test_the_symptom_absent_phrase_is_not_applied_off_a_numeric_node() -> None:
    assert _extract("no pain", node=_TEXT_NODE) == Extracted(value="no pain")


def test_english_number_word_with_trailing_punctuation_now_parses() -> None:
    assert _extract("seven.", node=_SEVERITY_NODE) == Extracted(value=7)


def test_each_devanagari_yes_word_is_a_yes_on_a_yes_no_node() -> None:
    for phrase in ("हो", "होय", "हां", "हाँ", "जी हां", "जी हाँ", "हो।"):
        assert _extract(phrase, node=_YES_NO_NODE, language=_MR) == Extracted(value=True), phrase


def test_the_language_name_alone_is_not_a_yes() -> None:
    assert _extract("मराठी", node=_YES_NO_NODE, language=_MR) == Extracted(value="मराठी")


def test_another_languages_name_with_yes_is_not_a_yes() -> None:
    result = _extract("हिंदी हो", node=_YES_NO_NODE, language=_MR)
    assert result == Extracted(value="हिंदी हो")


def test_yes_word_plus_other_words_is_not_a_yes() -> None:
    result = _extract("हो पण थोडा त्रास आहे", node=_YES_NO_NODE, language=_MR)
    assert result == Extracted(value="हो पण थोडा त्रास आहे")


def test_the_greeting_heard_in_a_real_call_is_not_a_yes() -> None:
    assert _extract("हॅलो.", node=_YES_NO_NODE, language=_MR) == Extracted(value="हॅलो.")


def test_devanagari_yes_is_left_as_text_on_a_free_text_node() -> None:
    assert _extract("हो", node=_TEXT_NODE, language=_MR) == Extracted(value="हो")


def test_devanagari_yes_is_never_a_number_on_a_severity_node() -> None:
    assert _extract("हो", node=_SEVERITY_NODE, language=_MR) == Extracted(value="हो")


def test_punctuation_only_utterance_is_not_a_yes() -> None:
    assert _extract("...", node=_YES_NO_NODE, language=_MR) == Extracted(value="...")


# --- 2026-10-06 test call: "हां, चलेगा" was re-asked; language names must switch ---


def test_yes_with_chalega_from_a_real_transcript_is_a_yes() -> None:
    assert _extract("हां, चलेगा।", node=_YES_NO_NODE, language=_MR) == Extracted(value=True)


def test_each_okay_style_yes_word_is_a_yes_on_a_yes_no_node() -> None:
    for phrase in ("चालेल", "हो चालेल", "चलेगा", "ठीक है", "ha chalega", "ho", "Haan"):
        assert _extract(phrase, node=_YES_NO_NODE, language=_MR) == Extracted(value=True), phrase


def test_okay_style_yes_is_left_as_text_on_a_free_text_node() -> None:
    assert _extract("चालेल.", node=_TEXT_NODE, language=_MR) == Extracted(value="चालेल.")


def test_devanagari_language_names_switch_language_even_with_asr_punctuation() -> None:
    for phrase, expected in (
        ("हिंदी.", SupportedLanguage.HINDI),
        ("इंग्लिश।", SupportedLanguage.ENGLISH),
        ("अंग्रेजी", SupportedLanguage.ENGLISH),
        ("English.", SupportedLanguage.ENGLISH),
    ):
        assert _extract(phrase, node=_YES_NO_NODE, language=_MR) == LanguageSwitchRequested(
            language=expected
        ), phrase


# --- widened vocabulary (2026-10-06): more yes / number / refusal / clinical words ---


def test_more_yes_words_are_a_yes_on_a_yes_no_node() -> None:
    for phrase in (
        "हां जी", "जी", "बरोबर", "सही है", "ओके", "ठीक आहे", "जरूर", "बिल्कुल",
        "okay", "theek hai", "ji haan", "sahi hai", "yeah", "Sure.",
    ):  # fmt: skip
        assert _extract(phrase, node=_YES_NO_NODE, language=_MR) == Extracted(value=True), phrase


def test_more_number_spellings_parse_on_a_severity_node() -> None:
    cases = {
        "सेवन": 7, "फाइव": 5, "टेन": 10, "जीरो": 0, "शुन्य": 0, "नव": 9,
        "saat": 7, "teen": 3, "dahaa": 10, "shunya": 0, "paach": 5,
    }  # fmt: skip
    for phrase, expected in cases.items():
        assert _extract(phrase, node=_SEVERITY_NODE, language=_MR) == Extracted(value=expected), (
            phrase
        )


def test_hindi_and_marathi_refusals_are_refused_even_with_punctuation() -> None:
    for phrase in ("नहीं बताना चाहता।", "सांगायचं नाही.", "रहने दो", "राहू द्या", "स्किप"):
        assert _extract(phrase, node=_SEVERITY_NODE, language=_MR) == Refused(), phrase


def test_a_bare_no_is_not_a_refusal() -> None:
    assert _extract("नहीं", node=_TEXT_NODE, language=_MR) == Extracted(value="नहीं")


def test_hindi_and_marathi_clinical_questions_are_routed_not_answered() -> None:
    """MD-07 in every supported language: dosage / stopping / diagnosis /
    prognosis questions never fall through to being stored as a free-text answer."""
    for phrase in (
        "मुझे कितनी गोली लेनी चाहिए",
        "खुराक कितनी है",
        "दवाई बंद कर दूं क्या",
        "गोळी किती घ्यायची",
        "औषध बदल करू का",
        "मला काय झालंय",
        "क्या बीमारी है मुझे",
    ):
        assert _extract(phrase, node=_TEXT_NODE, language=_MR) == ClinicalQuestionRaised(
            question_verbatim=phrase
        ), phrase


def test_compositional_language_switch_phrases() -> None:
    for phrase, expected in (
        ("हिंदी में बोलो", SupportedLanguage.HINDI),
        ("हिंदी प्लीज", SupportedLanguage.HINDI),
        ("please english", SupportedLanguage.ENGLISH),
        ("इंग्लिश में बात करो", SupportedLanguage.ENGLISH),
        ("hindi mein baat karo", SupportedLanguage.HINDI),
    ):
        assert _extract(phrase, node=_YES_NO_NODE, language=_MR) == LanguageSwitchRequested(
            language=expected
        ), phrase


def test_mixed_or_unrelated_language_mentions_are_not_a_switch() -> None:
    for phrase in ("hindi and english", "मला हिंदी आवडते", "english class today"):
        assert not isinstance(
            _extract(phrase, node=_TEXT_NODE, language=_MR), LanguageSwitchRequested
        ), phrase
