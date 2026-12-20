"""Mirrors ``care_api.db.enums.LanguageCode`` and
``providers.asr.base.SUPPORTED_LANGUAGES`` by value only, never by import — same
deliberate decoupling as ``CaptureState`` (state.py) and ``SymptomTrend``
(checkin.py), so dialogue-engine stays a zero-dependency library. All three
representations use identical string values, so converting at a package
boundary that already depends on both sides is a trivial constructor call, no
mapping table.
"""

from __future__ import annotations

import enum


class SupportedLanguage(enum.StrEnum):
    MARATHI = "mr"
    HINDI = "hi"
    ENGLISH = "en"
