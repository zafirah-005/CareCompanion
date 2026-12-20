"""PR-01: the end-of-day voice summary — a plain factual recap of today's
medication, activity and hydration, spoken near the end of the evening
check-in call. Deliberately excludes check-in itself (the call the patient is
*currently on* is that day's check-in — reporting "you completed today's
check-in" mid-call would be circular) and stays in the numbers-only register
dialogue_engine.progress_summary declares: no "improving"/"worsening"
language here — that judgement belongs to the dashboard and rules-engine, not
the patient-facing call (CLAUDE.md's layer-3 boundary).

Same plain-language source as checkin.py/closing.py. Draft — not
clinician-reviewed. Machine-translated mr/hi is allowed (see seed/__init__.py).
"""

from __future__ import annotations

from content_service.seed import SeedItem

ITEMS: tuple[SeedItem, ...] = (
    SeedItem(
        key="progress.summary.medication",
        kind="summary",
        body="Today you took {taken} of {scheduled} medicines.",
        body_mr="आज तुम्ही {scheduled} पैकी {taken} औषधे घेतली.",
        body_hi="आज आपने {scheduled} में से {taken} दवाइयाँ लीं.",
        variables=("taken", "scheduled"),
    ),
    SeedItem(
        key="progress.summary.activity",
        kind="summary",
        body="You completed {completed} of {scheduled} activity reminders today.",
        body_mr="आज तुम्ही {scheduled} पैकी {completed} हालचाली पूर्ण केल्या.",
        body_hi="आज आपने {scheduled} में से {completed} गतिविधियाँ पूरी कीं.",
        variables=("completed", "scheduled"),
    ),
    SeedItem(
        key="progress.summary.hydration",
        kind="summary",
        body="You completed {completed} of {scheduled} hydration reminders today.",
        body_mr="आज तुम्ही {scheduled} पैकी {completed} वेळा पाणी प्यायले.",
        body_hi="आज आपने {scheduled} में से {completed} बार पानी पिया.",
        variables=("completed", "scheduled"),
    ),
)
