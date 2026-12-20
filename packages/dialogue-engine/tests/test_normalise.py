from __future__ import annotations

from dialogue_engine.language import SupportedLanguage
from dialogue_engine.normalise import (
    Recognised,
    Unrecognised,
    detect_defer_request,
    detect_language_switch,
    normalise_quantity,
    normalise_time_of_day,
)

# --------------------------------------------------------------------------- #
# normalise_quantity (CV-13)
# --------------------------------------------------------------------------- #


class TestNormaliseQuantity:
    def test_a_marathi_code_mixed_quantity_word_is_recognised(self) -> None:
        assert normalise_quantity("do", language=SupportedLanguage.MARATHI) == Recognised(value=2)

    def test_a_hindi_quantity_word_is_recognised(self) -> None:
        assert normalise_quantity("teen", language=SupportedLanguage.HINDI) == Recognised(value=3)

    def test_an_english_quantity_word_is_recognised(self) -> None:
        assert normalise_quantity("two", language=SupportedLanguage.ENGLISH) == Recognised(value=2)

    def test_matching_is_case_and_whitespace_insensitive(self) -> None:
        assert normalise_quantity("  Do  ", language=SupportedLanguage.MARATHI) == Recognised(
            value=2
        )

    def test_a_word_outside_the_closed_vocabulary_is_unrecognised_not_guessed(self) -> None:
        assert normalise_quantity("umpteen", language=SupportedLanguage.ENGLISH) == Unrecognised()

    def test_a_word_from_a_different_languages_table_is_unrecognised(self) -> None:
        # "paanch" (5) is Hindi vocabulary; asking for it under English must not
        # silently fall through to another language's table.
        assert normalise_quantity("paanch", language=SupportedLanguage.ENGLISH) == Unrecognised()


# --------------------------------------------------------------------------- #
# normalise_time_of_day (CV-13)
# --------------------------------------------------------------------------- #


class TestNormaliseTimeOfDay:
    def test_a_marathi_time_of_day_word_normalises_to_the_english_label(self) -> None:
        assert normalise_time_of_day("sakali", language=SupportedLanguage.MARATHI) == Recognised(
            value="morning"
        )

    def test_a_hindi_time_of_day_word_is_recognised(self) -> None:
        assert normalise_time_of_day("shaam", language=SupportedLanguage.HINDI) == Recognised(
            value="evening"
        )

    def test_an_english_time_of_day_word_is_recognised(self) -> None:
        assert normalise_time_of_day("afternoon", language=SupportedLanguage.ENGLISH) == Recognised(
            value="afternoon"
        )

    def test_an_unrecognised_time_expression_is_never_guessed(self) -> None:
        assert (
            normalise_time_of_day("teatime", language=SupportedLanguage.ENGLISH) == Unrecognised()
        )


# --------------------------------------------------------------------------- #
# detect_language_switch (CV-11)
# --------------------------------------------------------------------------- #


class TestDetectLanguageSwitch:
    def test_a_marathi_switch_phrase_is_recognised_from_english(self) -> None:
        assert (
            detect_language_switch("marathi bola", language=SupportedLanguage.ENGLISH)
            is SupportedLanguage.MARATHI
        )

    def test_a_hindi_switch_phrase_is_recognised(self) -> None:
        assert (
            detect_language_switch("hindi mein bolo", language=SupportedLanguage.ENGLISH)
            is SupportedLanguage.HINDI
        )

    def test_an_english_switch_phrase_is_recognised_from_marathi(self) -> None:
        assert (
            detect_language_switch("switch to english", language=SupportedLanguage.MARATHI)
            is SupportedLanguage.ENGLISH
        )

    def test_asking_for_the_current_language_is_not_reported_as_a_switch(self) -> None:
        assert detect_language_switch("english", language=SupportedLanguage.ENGLISH) is None

    def test_unrelated_text_is_not_a_switch(self) -> None:
        assert (
            detect_language_switch("I have a headache", language=SupportedLanguage.ENGLISH) is None
        )


# --------------------------------------------------------------------------- #
# detect_defer_request (MD-14)
# --------------------------------------------------------------------------- #


class TestDetectDeferRequest:
    def test_an_english_defer_phrase_is_recognised(self) -> None:
        assert detect_defer_request("remind me later", language=SupportedLanguage.ENGLISH) is True

    def test_a_marathi_defer_phrase_is_recognised(self) -> None:
        assert detect_defer_request("nantar", language=SupportedLanguage.MARATHI) is True

    def test_a_hindi_defer_phrase_is_recognised(self) -> None:
        assert detect_defer_request("baad mein", language=SupportedLanguage.HINDI) is True

    def test_matching_is_case_and_whitespace_insensitive(self) -> None:
        assert detect_defer_request("  Later  ", language=SupportedLanguage.ENGLISH) is True

    def test_unrelated_text_is_not_a_defer_request(self) -> None:
        assert (
            detect_defer_request("I took it this morning", language=SupportedLanguage.ENGLISH)
            is False
        )

    def test_a_phrase_from_a_different_languages_table_is_not_recognised(self) -> None:
        assert detect_defer_request("nantar", language=SupportedLanguage.ENGLISH) is False

    def test_devanagari_language_names_with_asr_punctuation_are_switches(self) -> None:
        cases = (
            ("हिंदी.", SupportedLanguage.MARATHI, SupportedLanguage.HINDI),
            ("हिन्दी।", SupportedLanguage.MARATHI, SupportedLanguage.HINDI),
            ("इंग्लिश", SupportedLanguage.HINDI, SupportedLanguage.ENGLISH),
            ("अंग्रेजी.", SupportedLanguage.MARATHI, SupportedLanguage.ENGLISH),
            ("मराठी", SupportedLanguage.HINDI, SupportedLanguage.MARATHI),
        )
        for text, current, expected in cases:
            assert detect_language_switch(text, language=current) is expected, text

    def test_a_devanagari_language_name_for_the_current_language_is_not_a_switch(self) -> None:
        assert detect_language_switch("मराठी.", language=SupportedLanguage.MARATHI) is None

    def test_a_language_name_with_filler_words_is_a_switch(self) -> None:
        mr, hi, en = SupportedLanguage.MARATHI, SupportedLanguage.HINDI, SupportedLanguage.ENGLISH
        assert detect_language_switch("हिंदी में बोलो", language=mr) is hi
        assert detect_language_switch("english please", language=hi) is en
        assert detect_language_switch("marathi madhe bola", language=en) is mr

    def test_two_languages_or_other_words_are_not_a_switch(self) -> None:
        mr = SupportedLanguage.MARATHI
        assert detect_language_switch("hindi and english", language=mr) is None
        assert detect_language_switch("english class", language=mr) is None
        assert detect_language_switch("मराठी में बोलो", language=mr) is None
