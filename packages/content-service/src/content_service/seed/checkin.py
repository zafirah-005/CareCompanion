"""Daily check-in wellbeing openers — the first question
``dialogue_engine.checkin.build_morning_checkin`` / ``build_evening_checkin``
ask, at their default ``wellbeing_prompt_key``s (``checkin.py``'s
``_MORNING_WELLBEING_KEY`` / ``_EVENING_WELLBEING_KEY``).

Same plain-language source as greetings.py/closing.py: CDC's Clear
Communication Index (cdc.gov/ccindex/everydaywords) and "Plain Writing at CDC"
(cdc.gov/other/plainwriting.html). Draft — not clinician-reviewed.
"""

from __future__ import annotations

from content_service.seed import SeedItem

ITEMS: tuple[SeedItem, ...] = (
    SeedItem(
        key="checkin.wellbeing.morning",
        kind="question",
        body="Good morning. How are you feeling today?",
        body_mr="सुप्रभात. आज तुम्हाला कसं वाटतंय?",
        body_hi="सुप्रभात। आज आप कैसा महसूस कर रहे हैं?",
    ),
    SeedItem(
        key="checkin.wellbeing.evening",
        kind="question",
        body="Good evening. How have you been feeling this evening?",
        body_mr="शुभ संध्याकाळ. आज संध्याकाळी तुम्हाला कसं वाटतंय?",
        body_hi="शुभ संध्या। आज शाम आप कैसा महसूस कर रहे हैं?",
    ),
)
