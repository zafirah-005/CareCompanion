"""A concrete, non-model ``SlotExtractor`` (dialogue_engine.extraction) for the
voice-runner demo pipeline.

Layer 1 (Understanding) is where CLAUDE.md allows a model — but no LLM-backed
extractor exists in this repo yet (dialogue_engine.extraction.FakeSlotExtractor
is, by its own docstring, "the only implementation this phase ships"). Building
that is a separate piece of work. This extractor fills the seam with the same
closed-vocabulary, no-guessing discipline dialogue_engine.normalise already
uses for quantities and time-of-day: it recognises a small fixed set of
patterns and returns :class:`~dialogue_engine.extraction.NotUnderstood` (never
a best-effort parse) for anything outside them. It is honestly incomplete, not
a stand-in for real ASR-utterance understanding.

Language-switch detection reuses ``dialogue_engine.normalise.detect_language_switch``
directly — the same trigger-phrase table already shipped in dialogue-engine,
not a second one authored here.

Like every extractor, this module only ever decides what was said, never what
happens next — that stays ``dialogue_engine.engine.advance``'s job entirely.
"""

from __future__ import annotations

from dialogue_engine.extraction import (
    ClinicalQuestionRaised,
    Extracted,
    ExtractionResult,
    LanguageSwitchRequested,
    NotUnderstood,
    Refused,
)
from dialogue_engine.graph import Node
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.normalise import detect_language_switch
from dialogue_engine.validators import ValidationOk

# Illustrative starter set only, mirroring dialogue_engine.normalise's own
# honesty convention (see its _DEFER_REQUEST_PHRASES comment): a real phrase
# set is a linguistics dependency, not fabricated here.
_REFUSAL_PHRASES = frozenset(
    {
        "skip",
        "no comment",
        "i don't want to answer",
        "i dont want to answer",
        "prefer not to say",
        "i'd rather not say",
        "i would rather not say",
        "rather not say",
        # Hindi / Marathi, Devanagari. Deliberately no bare "नहीं"/"नको": that
        # is "no", an answer, not a refusal to answer.
        "स्किप",
        "नहीं बताना चाहता",
        "नहीं बताना चाहती",
        "बताना नहीं चाहता",
        "बताना नहीं चाहती",
        "नहीं बताऊंगा",
        "नहीं बताऊँगा",
        "नहीं बताऊंगी",
        "रहने दो",
        "रहने दीजिए",
        "सांगायचं नाही",
        "सांगायचे नाही",
        "सांगणार नाही",
        "सांगू इच्छित नाही",
        "राहू द्या",
        "राहू दे",
    }
)

# Dosage/diagnosis/prognosis/treatment-change trigger words (MD-07). Matching
# ANY of these routes the turn away from the current node entirely, to the
# fixed clinical-routing path — never answered here.
_CLINICAL_QUESTION_KEYWORDS = (
    "dosage",
    "dose should i",
    "how many tablets",
    "how many pills",
    "should i take more",
    "should i stop taking",
    "change my medicine",
    "change my medication",
    "what disease",
    "what's wrong with me",
    "whats wrong with me",
    "diagnosis",
    "prognosis",
    "am i going to",
    "will i die",
    "how long will this last",
    "is this normal",
    # Hindi / Marathi, Devanagari (MD-07 must hold in every supported language).
    "खुराक",
    "डोस",
    "कितनी गोली",
    "कितनी दवा",
    "कितनी टैबलेट",
    "कितने टैबलेट",
    "गोळी किती",
    "गोळ्या किती",
    "किती गोळ",
    "दवा बंद",
    "दवाई बंद",
    "दवा बदल",
    "दवाई बदल",
    "दवा छोड़",
    "औषध बंद",
    "औषध बदल",
    "औषध सोड",
    "क्या बीमारी",
    "कौन सी बीमारी",
    "कोणता आजार",
    "मला काय झाल",
    "मुझे क्या हुआ",
    "मर जाऊंगा",
    "मर जाऊँगा",
    "मर जाऊंगी",
    "मी मरणार",
    "कब तक ठीक",
    "कधी बरा",
    "क्या यह सामान्य",
    "हे सामान्य आहे",
)

_NUMBER_WORDS_EN: dict[str, int] = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}

# Marathi and Hindi number words, 0-10, Devanagari script (what Sarvam returns
# for an mr/hi call). One flat table rather than one per language: callers
# code-mix (today's mr calls returned Hindi words), and no word below means a
# different number in the other language. Both nasal spellings (पांच/पाच) are
# listed because ASR output varies; anything not listed is NotUnderstood-ish
# free text and gets re-asked, never guessed.
_NUMBER_WORDS_DEVANAGARI: dict[str, int] = {
    "शून्य": 0,
    "एक": 1,
    "दोन": 2,  # mr
    "दो": 2,  # hi
    "तीन": 3,
    "चार": 4,
    "पाच": 5,  # mr
    "पांच": 5,  # hi
    "पाँच": 5,  # hi
    "सहा": 6,  # mr
    "छह": 6,  # hi
    "छः": 6,  # hi
    "छे": 6,  # hi
    "सात": 7,
    "आठ": 8,
    "नऊ": 9,  # mr
    "नौ": 9,  # hi
    "दहा": 10,  # mr
    "दस": 10,  # hi
    # More ASR spellings seen/likely for the same numbers.
    "शुन्य": 0,
    "सून्य": 0,
    "जीरो": 0,
    "ज़ीरो": 0,
    "दोनो": 2,
    "तिन": 3,
    "चारो": 4,
    "पंच": 5,
    "नव": 9,  # mr
    "नउ": 9,  # mr
    # English number words as ASR spells them in Devanagari ("सेवन").
    "वन": 1,
    "टू": 2,
    "थ्री": 3,
    "फोर": 4,
    "फाइव": 5,
    "फाईव": 5,
    "सिक्स": 6,
    "सेवन": 7,
    "एट": 8,
    "नाइन": 9,
    "टेन": 10,
    # Romanised Hindi/Marathi, for when STT returns Latin script.
    "shunya": 0,
    "ek": 1,
    "don": 2,
    "teen": 3,
    "char": 4,
    "paach": 5,
    "panch": 5,
    "saha": 6,
    "chhah": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    "nav": 9,
    "dahaa": 10,
    "daha": 10,
    "das": 10,
}

# Devanagari yes for a yes/no node (the language handshake). Deliberately no
# "no" words and no bare "हा" (Marathi "this"): a wrong "no" would be recorded
# as a clinical answer elsewhere, and the handshake only needs the yes path.
_YES_WORDS_DEVANAGARI = frozenset(
    {
        "हो",
        "होय",
        "हां",
        "हाँ",
        "जी हां",
        "जी हाँ",
        # "that works / okay" — what a patient actually says to the handshake
        # ("हां, चलेगा", "हो चालेल"), seen in a 2026-10-06 test call.
        "चलेगा",
        "चलेगी",
        "चालेल",
        "चलेल",
        "ठीक",
        "ठीक है",
        "ठीक आहे",
        "जी",
        "हां जी",
        "हाँ जी",
        "हो जी",
        "होजी",
        "हांजी",
        "बरोबर",
        "सही",
        "सही है",
        "ओके",
        "ओके है",
        "अच्छा",
        "जरूर",
        "ज़रूर",
        "बिल्कुल",
        "बिलकुल",
        "सुरू करा",
        "शुरू करो",
        "शुरू करें",
        "चला",
        "चलो",
        "ठीक आहे चालेल",
        # Latin script, for when STT returns romanised speech (e.g. an en call).
        "ho",
        "hoy",
        "ha",
        "haan",
        "chalega",
        "chalel",
        "yeah",
        "yep",
        "ok",
        "okay",
        "sure",
        "correct",
        "right",
        "theek hai",
        "thik hai",
        "ji",
        "ji haan",
        "haanji",
        "sahi hai",
        "barobar",
        "jarur",
        "zarur",
    }
)

# The one language name that may accompany a yes, keyed by the call's CURRENT
# language: "मराठी हो" on a Marathi call confirms it; "हिंदी हो" on a Marathi
# call is ambiguous, so it is not a yes.
_OWN_LANGUAGE_NAMES: dict[SupportedLanguage, frozenset[str]] = {
    SupportedLanguage.MARATHI: frozenset({"मराठी"}),
    SupportedLanguage.HINDI: frozenset({"हिंदी", "हिन्दी"}),
    SupportedLanguage.ENGLISH: frozenset({"इंग्रजी", "अंग्रेजी", "अंग्रेज़ी", "इंग्लिश"}),
}

# ASR adds sentence punctuation ("दहा.", "हो हो।") the closed vocabulary must
# not be defeated by.
_EDGE_PUNCTUATION = " .,?!।"


class HeuristicSlotExtractor:
    """Deterministic ``SlotExtractor``: refusal / language-switch / clinical-
    question detection by closed vocabulary, then a best-effort number parse
    for a severity-style answer, falling back to the raw trimmed text. Every
    node's own validator (dialogue_engine.validators) is what actually decides
    whether the extracted value is acceptable — this only pulls a candidate
    value out of the utterance."""

    def extract(
        self, *, utterance: str, node: Node, language: SupportedLanguage
    ) -> ExtractionResult:
        text = utterance.strip()
        if not text:
            return NotUnderstood()

        lowered = text.lower()

        if lowered.strip(_EDGE_PUNCTUATION) in _REFUSAL_PHRASES:
            return Refused()

        switch = detect_language_switch(lowered, language=language)
        if switch is not None:
            return LanguageSwitchRequested(language=switch)

        if any(keyword in lowered for keyword in _CLINICAL_QUESTION_KEYWORDS):
            return ClinicalQuestionRaised(question_verbatim=text)

        number = _parse_number(lowered)
        if number is not None:
            return Extracted(value=number)

        # Natural speech on a numeric (severity-style) node: "अरे तीन रे गधे तीन",
        # "मला शून्य वेदना", "no pain". Bounded and closed-vocabulary — see
        # _parse_number_in_sentence / _is_symptom_absent. The node's own validator
        # still decides whether the value is acceptable.
        if _is_numeric_node(node):
            number = _parse_number_in_sentence(lowered)
            if number is None and _is_symptom_absent(lowered):
                number = 0
            if number is not None:
                return Extracted(value=number)

        if _is_yes_no_node(node) and _is_yes(lowered, language=language):
            return Extracted(value=True)

        return Extracted(value=text)


def _tokens(lowered: str) -> list[str]:
    return [t for t in (w.strip(_EDGE_PUNCTUATION) for w in lowered.split()) if t]


def _parse_number(lowered: str) -> int | None:
    """One number, or the same number repeated for emphasis ("तीन तीन"). Two
    DIFFERENT numbers ("one two") are not a single answer, so → None."""
    values = {_parse_number_token(t) for t in _tokens(lowered)}
    if len(values) != 1:
        return None
    return values.pop()


def _parse_number_token(token: str) -> int | None:
    # isdecimal, not isdigit: isdigit is also true for characters like "²"
    # that int() cannot convert. Devanagari digits (७, १०) are decimal.
    if token.isdecimal():
        return int(token)
    return _NUMBER_WORDS_EN.get(token, _NUMBER_WORDS_DEVANAGARI.get(token))


#: A sentence longer than this is not "an answer with a little filler" — it is
#: someone telling a story, and a number inside it is not safely theirs.
_MAX_SENTENCE_TOKENS = 8

#: Words that make a number in a sentence something other than a severity
#: rating: a duration ("तीन दिन से"), a frequency ("दो बार") or a fraction
#: ("7 out of 10"). Any of these blocks sentence-level extraction entirely.
_QUANTITY_CONTEXT_WORDS = frozenset(
    {
        # en
        "day", "days", "hour", "hours", "minute", "minutes", "week", "weeks",
        "month", "months", "year", "years", "time", "times", "out", "of",
        "since", "ago", "mg", "ml", "tablet", "tablets", "pill", "pills",
        # hi / mr
        "दिन", "दिवस", "दिवसांपासून", "दिनों", "घंटे", "घंटा", "तास", "मिनट", "मिनिट",
        "हफ्ते", "हफ्ता", "आठवडे", "आठवडा", "महीने", "महिना", "महिने", "साल", "वर्ष",
        "बार", "वेळा", "बजे", "वाजता", "में", "से", "पैकी", "मधून", "गोली", "गोळ्या",
        "गोळी", "टैबलेट", "एमजी",
    }
)  # fmt: skip

#: Number words that are also ordinary words ("एक दम ठीक" = "perfectly fine",
#: "no one", "teen"). Fine as a bare answer, never lifted out of a sentence.
_AMBIGUOUS_NUMBER_WORDS = frozenset(
    {"एक", "दो", "नव", "एट", "फोर", "वन", "टू", "one", "ek", "teen", "छे", "don", "das"}
)

#: Short, explicit "no symptom" statements → severity 0. Deliberately NOT a bare
#: "no"/"नहीं"/"नाही": "no" to "how bad is the pain, 0 to 10?" is ambiguous. Each
#: entry is a token sequence that must appear contiguously. DRAFT vocabulary —
#: a clinician/native speaker should review it before real use.
_SYMPTOM_ABSENT_PHRASES: tuple[tuple[str, ...], ...] = (
    # en
    ("no", "pain"),
    ("no", "problem"),
    ("no", "problems"),
    ("no", "trouble"),
    ("no", "difficulty"),
    ("no", "breathlessness"),
    ("not", "at", "all"),
    # hi
    ("कोई", "दिक्कत", "नहीं"),
    ("कोई", "तकलीफ", "नहीं"),
    ("कोई", "परेशानी", "नहीं"),
    ("कोई", "दर्द", "नहीं"),
    ("दिक्कत", "नहीं"),
    ("तकलीफ", "नहीं"),
    ("परेशानी", "नहीं"),
    ("दर्द", "नहीं"),
    ("नहीं", "हो", "रही", "दिक्कत"),
    ("नहीं", "हो", "रहा", "दर्द"),
    ("नहीं", "हो", "रही", "तकलीफ"),
    ("नहीं", "हो", "रही", "परेशानी"),
    ("नहीं", "हो", "रहा", "है"),
    ("नहीं", "हो", "रही", "है"),
    # mr
    ("काही", "त्रास", "नाही"),
    ("त्रास", "नाही"),
    ("वेदना", "नाही"),
    ("दुखत", "नाही"),
    ("काही", "दुखत", "नाही"),
)


def _is_numeric_node(node: Node) -> bool:
    """True for a node whose validator accepts integers (severity scales) — never
    for free text or yes/no, where a stray number must not become the answer."""
    return any(isinstance(node.validator(probe), ValidationOk) for probe in range(11))


def _parse_number_in_sentence(lowered: str) -> int | None:
    """Exactly one distinct number in a SHORT utterance, ignoring filler words.

    Refuses (→ None, so the turn is re-asked, never guessed) when: the sentence is
    long; two different numbers appear; a duration/frequency/fraction word is
    present; or the only number word is one that doubles as an ordinary word."""
    tokens = _tokens(lowered)
    if not tokens or len(tokens) > _MAX_SENTENCE_TOKENS:
        return None
    if any(t in _QUANTITY_CONTEXT_WORDS for t in tokens):
        return None
    found = [(t, _parse_number_token(t)) for t in tokens]
    numbers = {value for _, value in found if value is not None}
    if len(numbers) != 1:
        return None
    if any(value is not None and t in _AMBIGUOUS_NUMBER_WORDS for t, value in found):
        return None
    return numbers.pop()


def _is_symptom_absent(lowered: str) -> bool:
    tokens = tuple(_tokens(lowered))
    if not tokens or len(tokens) > _MAX_SENTENCE_TOKENS:
        return False
    if any(_parse_number_token(t) is not None for t in tokens):
        return False
    return any(
        tokens[i : i + len(phrase)] == phrase
        for phrase in _SYMPTOM_ABSENT_PHRASES
        for i in range(len(tokens) - len(phrase) + 1)
    )


def _is_yes_no_node(node: Node) -> bool:
    """True only for a node whose own validator turns English "yes" into True
    (yes_no). Devanagari yes is then mapped for that node alone — a bare "हो"
    on a free-text or medication node keeps its old meaning."""
    result = node.validator("yes")
    return isinstance(result, ValidationOk) and result.normalised_value is True


def _is_yes(lowered: str, *, language: SupportedLanguage) -> bool:
    """Every token is a yes word, optionally one repeat ("हो हो"), or the
    current language's own name next to a yes ("मराठी हो"). The language name
    alone is not a yes."""
    tokens = _tokens(lowered)
    if not tokens:
        return False
    joined = " ".join(tokens)
    if joined in _YES_WORDS_DEVANAGARI:
        return True
    own_names = _OWN_LANGUAGE_NAMES.get(language, frozenset())
    words = [t for t in tokens if t not in own_names]
    if not words:
        return False
    # "जी हां" is a two-token yes, so match on the joined remainder or on all
    # single-token yes words.
    remainder = " ".join(words)
    return remainder in _YES_WORDS_DEVANAGARI or all(w in _YES_WORDS_DEVANAGARI for w in words)
