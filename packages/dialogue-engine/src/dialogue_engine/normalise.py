"""CV-13: regional-expression normalisation for the bounded vocabulary
docs/architecture.md names — quantities and time-of-day, spoken as code-mixed
Marathi/Hindi/English ("do goli", "sakali").

Deliberately NOT a model call: the vocabulary is small and closed, so a lookup
table is more testable and auditable than an LLM for this slice, and it keeps
this package dependency-free and mypy-strict. A miss is :class:`Unrecognised`,
never a best-effort parse — CLAUDE.md's never-guess rule applies to a code-mixed
quantity or time expression exactly as it does to any other slot value.

This module ships the normalisation and switch-detection *primitives* only. It
is not wired into ``checkin.py``'s graph — none of check-in's current nodes ask
for a quantity or time-of-day value. ``medication.py``'s ``dose_confirmation()``
node is the first real consumer (MD-12/13/14): a concrete
:class:`~dialogue_engine.extraction.SlotExtractor` for that node should call
these functions rather than reinvent the vocabulary.
"""

from __future__ import annotations

from dataclasses import dataclass

from dialogue_engine.language import SupportedLanguage


@dataclass(frozen=True)
class Recognised:
    value: int | str


@dataclass(frozen=True)
class Unrecognised:
    """The text matched nothing in the closed vocabulary — never fuzzy-matched
    or guessed. The caller should treat this exactly like
    :class:`~dialogue_engine.extraction.NotUnderstood`."""


NormaliseResult = Recognised | Unrecognised

# Numerals as commonly spoken over the phone, code-mixed with English dosage
# talk ("do goli" = "two tablets"). Exact match only, on lower-cased,
# stripped text.
_QUANTITY_WORDS: dict[SupportedLanguage, dict[str, int]] = {
    SupportedLanguage.MARATHI: {
        "ek": 1,
        "don": 2,
        "do": 2,
        "teen": 3,
        "char": 4,
        "paach": 5,
    },
    SupportedLanguage.HINDI: {
        "ek": 1,
        "do": 2,
        "teen": 3,
        "chaar": 4,
        "char": 4,
        "paanch": 5,
    },
    SupportedLanguage.ENGLISH: {
        "one": 1,
        "two": 2,
        "three": 3,
        "four": 4,
        "five": 5,
    },
}

# Regional time-of-day expressions, normalised to a fixed set of English labels
# ("sakali" = "morning") — never a clock time, since a patient means the part
# of the day, not a precise hour.
_TIME_OF_DAY_WORDS: dict[SupportedLanguage, dict[str, str]] = {
    SupportedLanguage.MARATHI: {
        "sakali": "morning",
        "dupari": "afternoon",
        "sandhyakali": "evening",
        "ratri": "night",
    },
    SupportedLanguage.HINDI: {
        "subah": "morning",
        "dopahar": "afternoon",
        "shaam": "evening",
        "raat": "night",
    },
    SupportedLanguage.ENGLISH: {
        "morning": "morning",
        "afternoon": "afternoon",
        "evening": "evening",
        "night": "night",
    },
}

# Short trigger phrases recognised as "please continue in this language" — not
# an exhaustive grammar, just the closed set of phrasings this module commits
# to recognising without a model.
#
# Devanagari entries are what Sarvam actually returns for an mr/hi call (the
# language name spoken on its own comes back as "हिंदी", "इंग्लिश"), in the
# spellings seen across ASR output: both nasal forms and both English names.
_LANGUAGE_SWITCH_PHRASES: dict[SupportedLanguage, frozenset[str]] = {
    SupportedLanguage.MARATHI: frozenset(
        {"marathi madhe bola", "marathi bola", "marathi", "मराठी", "मराठीत बोला"}
    ),
    SupportedLanguage.HINDI: frozenset(
        {
            "hindi madhe bola",
            "hindi mein bolo",
            "hindi",
            "हिंदी",
            "हिन्दी",
            "हिंदी में बोलो",
            "हिंदी मध्ये बोला",
        }
    ),
    SupportedLanguage.ENGLISH: frozenset(
        {
            "speak in english",
            "english madhe bola",
            "switch to english",
            "english",
            "इंग्लिश",
            "इंग्रजी",
            "अंग्रेजी",
            "अंग्रेज़ी",
            "इंग्लिश में बोलो",
            "अंग्रेजी में बोलो",
            "इंग्रजीत बोला",
        }
    ),
}

# One language name per token, Latin and Devanagari (Sarvam returns Devanagari
# for mr/hi calls, and spells the English name phonetically).
_LANGUAGE_NAME_TOKENS: dict[str, SupportedLanguage] = {
    "marathi": SupportedLanguage.MARATHI,
    "मराठी": SupportedLanguage.MARATHI,
    "मराठीत": SupportedLanguage.MARATHI,
    "hindi": SupportedLanguage.HINDI,
    "हिंदी": SupportedLanguage.HINDI,
    "हिन्दी": SupportedLanguage.HINDI,
    "हिंदीत": SupportedLanguage.HINDI,
    "english": SupportedLanguage.ENGLISH,
    "इंग्लिश": SupportedLanguage.ENGLISH,
    "इंग्रजी": SupportedLanguage.ENGLISH,
    "इंग्रजीत": SupportedLanguage.ENGLISH,
    "अंग्रेजी": SupportedLanguage.ENGLISH,
    "अंग्रेज़ी": SupportedLanguage.ENGLISH,
}

# Words that may surround a language name in a switch request without changing
# its meaning: "in", "please", "speak", "बोलो", "में", "मध्ये", "प्लीज़"…
_SWITCH_FILLER_TOKENS = frozenset(
    {
        "in",
        "to",
        "speak",
        "talk",
        "switch",
        "continue",
        "please",
        "pls",
        "with",
        "mein",
        "me",
        "mai",
        "madhe",
        "bolo",
        "bola",
        "bol",
        "baat",
        "baatcheet",
        "karo",
        "kara",
        "kijiye",
        "kijie",
        "chalu",
        "में",
        "मे",
        "मध्ये",
        "मधे",
        "बोलो",
        "बोला",
        "बोल",
        "बोलिए",
        "बात",
        "करो",
        "करा",
        "कीजिए",
        "कृपया",
        "प्लीज",
        "प्लीज़",
        "चालू",
        "सुरू",
    }
)

# ASR adds sentence punctuation ("हिंदी.", "English।") that must not defeat a
# closed trigger-phrase match.
_EDGE_PUNCTUATION = " .,?!।"


# Closed-vocabulary "remind me later" trigger phrases — illustrative starter
# set only, mirroring _LANGUAGE_SWITCH_PHRASES's honesty convention: a real
# extractor's phrase set is a content/linguistics dependency, not fabricated
# here.
_DEFER_REQUEST_PHRASES: dict[SupportedLanguage, frozenset[str]] = {
    SupportedLanguage.MARATHI: frozenset({"nantar athva karun de", "thoda vela ne", "nantar"}),
    SupportedLanguage.HINDI: frozenset({"baad mein yaad dilana", "thodi der baad", "baad mein"}),
    SupportedLanguage.ENGLISH: frozenset(
        {"remind me later", "call me back later", "ask me later", "later"}
    ),
}


def normalise_quantity(text: str, *, language: SupportedLanguage) -> NormaliseResult:
    key = text.strip().lower()
    match = _QUANTITY_WORDS.get(language, {}).get(key)
    if match is None:
        return Unrecognised()
    return Recognised(value=match)


def normalise_time_of_day(text: str, *, language: SupportedLanguage) -> NormaliseResult:
    key = text.strip().lower()
    match = _TIME_OF_DAY_WORDS.get(language, {}).get(key)
    if match is None:
        return Unrecognised()
    return Recognised(value=match)


def detect_language_switch(text: str, *, language: SupportedLanguage) -> SupportedLanguage | None:
    """Does ``text`` ask to continue in a different supported language? Returns
    the requested language, or ``None`` if nothing in the closed trigger-phrase
    set matched — building block for a concrete ``SlotExtractor`` to compose
    with :class:`~dialogue_engine.extraction.LanguageSwitchRequested` (CV-11).

    Only ever returns a language *other than* ``language`` — the caller already
    knows what language it's currently in, so a phrase that happens to match
    the current language's own trigger set isn't a switch worth reporting.
    """
    key = text.strip(_EDGE_PUNCTUATION).lower()
    for candidate, phrases in _LANGUAGE_SWITCH_PHRASES.items():
        if candidate is not language and key in phrases:
            return candidate

    # Compositional match: a language name plus only filler words ("हिंदी में
    # बोलो", "english please", "marathi madhe bola"). Every token must be a
    # language name or a filler, and the names must all be the same language —
    # "English class" or "hindi and english" is not a request, so → None.
    named: set[SupportedLanguage] = set()
    for token in key.split():
        token = token.strip(_EDGE_PUNCTUATION)
        if not token:
            continue
        name = _LANGUAGE_NAME_TOKENS.get(token)
        if name is not None:
            named.add(name)
        elif token not in _SWITCH_FILLER_TOKENS:
            return None
    if len(named) == 1:
        (candidate,) = named
        if candidate is not language:
            return candidate
    return None


def detect_defer_request(text: str, *, language: SupportedLanguage) -> bool:
    """Does ``text`` ask to be reminded again later, rather than answering
    whether a dose was taken? Closed-vocabulary trigger-phrase match, mirroring
    :func:`detect_language_switch`'s pattern exactly — building block for a
    concrete ``SlotExtractor`` composing :func:`dose_confirmation`'s
    ``{"defer": True}`` shape (MD-14)."""
    key = text.strip().lower()
    return key in _DEFER_REQUEST_PHRASES.get(language, frozenset())
