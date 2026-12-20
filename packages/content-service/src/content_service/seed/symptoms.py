"""Symptom severity questions on the standard 0-10 Numeric Rating Scale (NRS).

The 0 = no [symptom] / 10 = worst [symptom] imaginable framing is a real,
widely used, publicly documented clinical convention, not invented here —
see the U.S. Department of Veterans Affairs' Pain Numeric Rating Scale
(va.gov/PAINMANAGEMENT/docs/Pain_Numberic_Rating_Scale.pdf) and Kaiser
Permanente's patient-facing explainer, "Learning About the 0-to-10 Pain
Scale" (healthy.kaiserpermanente.org/health-wellness/health-encyclopedia/
he.learning-about-the-0-to-10-pain-scale.abs0043). Both state the same
anchors: 0 = no pain, 10 = worst pain imaginable. The breathlessness item
below adapts the identical 0-10 anchor convention to a different symptom
(``symptoms_config.symptom`` in db/schema.sql lists breathlessness alongside
pain, weakness, dizziness) — the NRS format is symptom-agnostic; the specific
wording is original. Draft — not clinician-reviewed. ``body_mr``/``body_hi``
are machine-translated draft, per the 2026-09-09 constraint change in
``content_service.seed``'s module docstring.
"""

from __future__ import annotations

from content_service.seed import SeedItem

ITEMS: tuple[SeedItem, ...] = (
    SeedItem(
        key="symptom.pain.severity_0_10",
        kind="question",
        body=(
            "On a scale of 0 to 10, where 0 means no pain and 10 means the "
            "worst pain you can imagine, how much pain are you in right now?"
        ),
        body_mr=(
            "0 ते 10 च्या प्रमाणात, जिथे 0 म्हणजे वेदना नाही आणि 10 म्हणजे तुम्ही कल्पना "
            "करू शकता ती सर्वात तीव्र वेदना, आत्ता तुम्हाला किती वेदना होत आहेत?"
        ),
        body_hi=(
            "0 से 10 के पैमाने पर, जहां 0 का मतलब है कोई दर्द नहीं और 10 का मतलब है "
            "सबसे तेज़ दर्द जिसकी आप कल्पना कर सकते हैं, अभी आपको कितना दर्द हो रहा है?"
        ),
    ),
    SeedItem(
        key="symptom.breathlessness.severity_0_10",
        kind="question",
        body=(
            "On a scale of 0 to 10, where 0 means no difficulty breathing and "
            "10 means the worst breathing difficulty you can imagine, how "
            "would you rate your breathing right now?"
        ),
        body_mr=(
            "0 ते 10 च्या प्रमाणात, जिथे 0 म्हणजे श्वास घेण्यास अजिबात त्रास नाही आणि 10 "
            "म्हणजे तुम्ही कल्पना करू शकता तो सर्वात तीव्र त्रास, आत्ता तुम्ही तुमच्या "
            "श्वासाला किती गुण द्याल?"
        ),
        body_hi=(
            "0 से 10 के पैमाने पर, जहां 0 का मतलब है सांस लेने में कोई दिक्कत नहीं और 10 "
            "का मतलब है सबसे ज़्यादा सांस लेने में तकलीफ़ जिसकी आप कल्पना कर सकते हैं, "
            "अभी आप अपनी सांस को कितना अंक देंगे?"
        ),
    ),
)
