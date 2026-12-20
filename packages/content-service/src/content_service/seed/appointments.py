"""AP-03/AP-04: the attendance-confirmation RSVP question and the patient-
facing acknowledgement after a reschedule request.

mr/hi wording below is machine-translated draft (see
``content_service.seed``'s module docstring for the 2026-09-09 constraint
change) — still ``draft``, and still a content-authoring dependency for
clinician/native-speaker review before ``approval_state`` moves off ``draft``.
"""

from __future__ import annotations

from content_service.seed import SeedItem

ITEMS: tuple[SeedItem, ...] = (
    SeedItem(
        key="appointments.confirm_attendance",
        kind="question",
        body=(
            "This is about your {kind} appointment on {scheduled_for} at {location}. "
            "Will you be able to attend?"
        ),
        body_mr=(
            "हे तुमच्या {scheduled_for} रोजी {location} येथील {kind} अपॉइंटमेंटबद्दल आहे. "
            "तुम्ही येऊ शकाल का?"
        ),
        body_hi=(
            "यह आपकी {scheduled_for} को {location} पर होने वाली {kind} अपॉइंटमेंट के बारे में है। "
            "क्या आप आ पाएंगे?"
        ),
        variables=("kind", "scheduled_for", "location"),
    ),
    SeedItem(
        key="appointments.reschedule_acknowledged",
        kind="script",
        body="No problem — I've let your care team know you'd like to reschedule.",
        body_mr="काही हरकत नाही — तुम्हाला अपॉइंटमेंट पुढे ढकलायची आहे हे मी तुमच्या केअर टीमला कळवलं आहे.",
        body_hi=(
            "कोई बात नहीं — मैंने आपकी केयर टीम को बता दिया है कि आप अपॉइंटमेंट को फिर से "
            "शेड्यूल करना चाहते हैं।"
        ),
    ),
)
