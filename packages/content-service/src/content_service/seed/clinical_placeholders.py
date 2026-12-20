"""Clinical-adjacent scripted content — filled from published public-health
sources, NOT clinician-authored or clinician-approved.

2026-09-09: the fixed ``[PLACEHOLDER]`` marker previously here was replaced
with real wording, adapted only from published first-aid-level guidance
(WHO/NHS/MoHFW), nothing novel, with the source cited per item. See each
``SeedItem`` below for its citation. Every item stays ``approval_state=draft``
— ``resolve_for_speech`` still refuses draft content outside
``allow_draft_content`` (dev-only) environments — and is recorded here as

    authorised_by: "project owner, pending clinical review"

not a clinician name: CLAUDE.md's own requirement for this content
("emergency script, wound care, is-this-normal, missed-dose guidance...
require a licensed clinician's authorship and sign-off") is NOT satisfied by
this change. Drafting from public sources is a different, lesser thing than
clinical sign-off, and this module's contents must not be approved (moved off
``draft``) until an actual licensed clinician reviews them. Nothing here is
machine-translated into mr/hi (unlike every other seed module as of the same
date) — extending that to first-aid/emergency wording is a separate,
not-yet-given authorisation.

``clinical.is_this_normal`` is deliberately NOT a normalcy judgement: saying a
symptom "is normal" or "isn't normal" for a specific patient is itself the
kind of diagnostic/prognostic call CLAUDE.md reserves to a human, and
``voice_runner.extraction``'s own keyword list already routes the literal
phrase "is this normal" to the fixed ``refusal.clinical_question`` path, not
to this key. Its wording here mirrors that same redirect, generalised to
non-emergency recovery questions, rather than attempting an assessment.
"""

from __future__ import annotations

from content_service.seed import SeedItem

ITEMS: tuple[SeedItem, ...] = (
    # Source: WHO's cardiovascular-disease fact sheet (who.int/news-room/
    # fact-sheets/detail/cardiovascular-diseases-(cvds)) and NHS's "Heart
    # attack" patient page (nhs.uk/conditions/heart-attack/) both lead with
    # "call your emergency number immediately" and, while waiting, to sit or
    # lie down, stay calm, and loosen tight clothing. The emergency number
    # cited is India's MoHFW/National Health Mission 108 ambulance service
    # (nhm.gov.in) alongside 112, India's unified emergency number
    # (dial112.gov.in) — both government-published, not invented here.
    # Deliberately omits NHS's own aspirin-while-waiting advice: that is
    # medication guidance, which CLAUDE.md never allows this layer to give,
    # published source or not.
    SeedItem(
        key="emergency.chest_pain",
        kind="script",
        body=(
            "This sounds like it could be a medical emergency. Please call 108 or 112 "
            "right away, or ask someone nearby to call for you. While you wait for help: "
            "sit or lie down somewhere safe, try to stay calm, and loosen any tight "
            "clothing. Do not drive yourself. I'm letting your care team know now."
        ),
    ),
    # Source: NHS's "Treating cuts and grazes" (nhs.uk/conditions/
    # cuts-and-grazes/) and "Surgical site infection" patient advice
    # (nhs.uk/conditions/surgical-site-infection/) on the standard signs of
    # wound infection (redness, swelling, warmth, pus/discharge, fever) and
    # when to seek care; WHO's "Global Guidelines for the Prevention of
    # Surgical Site Infection" documents the same signs. Keeping the area
    # clean/dry and following the discharge dressing plan is standard
    # post-operative wound-care advice on both sites.
    SeedItem(
        key="clinical.wound_care",
        kind="answer",
        body=(
            "Keep the area clean and dry, and follow the dressing-change instructions "
            "your care team gave you. If it looks red, swollen, or warm, or has pus, a "
            "bad smell, or you develop a fever, please contact your care team promptly — "
            "those can be signs of infection. If the wound is bleeding heavily or comes "
            "apart, seek urgent medical care right away."
        ),
    ),
    # Not a normalcy judgement — see the module docstring above. Framing
    # ("if you're not sure, or it's new or getting worse, contact us rather
    # than wait") mirrors the standard escalation language in NHS
    # post-operative/discharge advice leaflets (e.g. nhs.uk's "Recovering
    # from surgery" guidance) and WHO's discharge-communication guidance,
    # which consistently tell patients to contact their care team rather than
    # self-assess when uncertain.
    SeedItem(
        key="clinical.is_this_normal",
        kind="answer",
        body=(
            "Everyone recovers a little differently, so that's not something I can judge "
            "for you. If you're worried, or if it's new, getting worse, or doesn't feel "
            "right, please contact your care team — it's always safer to check than to wait."
        ),
    ),
    # Source: NHS's "What should I do if I miss a dose of my medicine?"
    # (nhs.uk/common-health-questions/medicines/what-should-i-do-if-i-miss-a-
    # dose-of-my-medicine/) — its published general rule ("take it as soon as
    # you remember unless it's nearly time for the next one, in which case
    # skip it — never take a double dose") plus its own caveat to check the
    # leaflet or ask a pharmacist, which this keeps front and centre given
    # WHO's medication-adherence guidance (Sabaté ed., "Adherence to
    # Long-Term Therapies", WHO 2003) on why patient-specific guidance from a
    # provider matters most for timing-sensitive medicines.
    SeedItem(
        key="clinical.missed_dose_guidance",
        kind="answer",
        body=(
            "As a general rule, if you miss a dose, take it as soon as you remember — "
            "unless it's nearly time for your next one, in which case skip the missed dose "
            "and continue as normal. Never take a double dose to make up for a missed one. "
            "This can vary by medicine, though, so please check the leaflet that came with "
            "it or ask your pharmacist or care team, especially for medicines like insulin "
            "or blood thinners where timing matters."
        ),
    ),
)
