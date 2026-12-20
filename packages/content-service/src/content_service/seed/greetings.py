"""Check-in call openers.

Style (short sentences, active voice, second person, everyday words), not
these exact words, follows CDC's public plain-language guidance for health
communication: the Clear Communication Index / "Everyday Words for Public
Health Communication" (cdc.gov/ccindex/everydaywords) and "Plain Writing at
CDC" (cdc.gov/other/plainwriting.html). Draft — not clinician-reviewed.
"""

from __future__ import annotations

from content_service.seed import SeedItem

ITEMS: tuple[SeedItem, ...] = (
    SeedItem(
        key="greeting.checkin_opening",
        kind="script",
        body="Hello, this is your care companion calling to check on you today.",
        body_mr="नमस्कार, मी तुमची केअर कंपॅनियन आहे, आज तुमची विचारपूस करण्यासाठी कॉल करत आहे.",
        body_hi="नमस्ते, मैं आपकी केयर कंपैनियन बोल रही हूं, आज आपका हाल जानने के लिए कॉल कर रही हूं।",
    ),
)
