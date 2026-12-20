"""CV-10 / CV-11: the language handshake and mid-call switch acknowledgement.

Most patients' preferred language is mr/hi, so ``language_handshake.confirm``
is the very first thing a real call plays for them. ``body_mr``/``body_hi``
below are machine-translated drafts (see ``content_service.seed``'s module
docstring for the 2026-09-09 constraint change) — draft, not clinician/
native-speaker reviewed, so ``resolve_for_speech`` still refuses them outside
``allow_draft_content`` environments. Note the acknowledgement text itself is
language-specific in meaning ("continuing in English" vs. "continuing in
Marathi"/"continuing in Hindi") rather than a literal translation of the
English sentence.
"""

from __future__ import annotations

from content_service.seed import SeedItem

ITEMS: tuple[SeedItem, ...] = (
    SeedItem(
        key="language_handshake.confirm",
        kind="question",
        body=(
            "We have you down for English. If that's right, just say yes. If "
            "you'd prefer Marathi or Hindi instead, please say so now."
        ),
        body_mr=(
            "आमच्याकडे तुमची भाषा मराठी नोंदवली आहे. हे बरोबर असेल तर \"हो\" म्हणा. "
            "जर तुम्हाला इंग्रजी किंवा हिंदी भाषा हवी असेल, तर आत्ता तसं सांगा."
        ),
        body_hi=(
            "हमारे पास आपकी भाषा हिंदी दर्ज है। अगर यह सही है, तो \"हां\" कहें। "
            "अगर आप इसके बजाय अंग्रेज़ी या मराठी में बात करना चाहते हैं, तो अभी बताएं।"
        ),
    ),
    # CV-10 keypad menu: one line per language, and the call plays each line
    # in its OWN language (hi, then mr, then en) — so, like the switch
    # acknowledgement, each body names its own language rather than
    # translating the English one. The digit comes from
    # dialogue_engine.language_handshake.LANGUAGE_MENU, never from this text.
    SeedItem(
        key="language_menu.option",
        kind="question",
        body="For English, press {digit}.",
        body_mr="मराठीसाठी {digit} दाबा.",
        body_hi="हिंदी के लिए {digit} दबाएं।",
        variables=("digit",),
    ),
    SeedItem(
        key="language_switch.acknowledged",
        kind="script",
        body="Okay, continuing in English.",
        body_mr="ठीक आहे, आता मराठीत बोलूया.",
        body_hi="ठीक है, अब हिंदी में बात करते हैं।",
    ),
)
