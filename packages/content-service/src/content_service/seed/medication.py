"""MD-12/13/14: the dose confirmation question and the two deferral
acknowledgement scripts.

mr/hi wording below is machine-translated draft (see
``content_service.seed``'s module docstring for the 2026-09-09 constraint
change) — still ``draft``, and still a content-authoring dependency for
clinician/native-speaker review before ``approval_state`` moves off ``draft``.
"""

from __future__ import annotations

from content_service.seed import SeedItem

ITEMS: tuple[SeedItem, ...] = (
    SeedItem(
        key="medication.confirm_taken",
        kind="question",
        body=(
            "Did you take your {quantity} of {medication_name}? If not, please tell me "
            "why, or say you'd like a reminder later."
        ),
        body_mr=(
            "तुम्ही तुमचं {medication_name} चं {quantity} घेतलं का? नसेल घेतलं तर, कृपया "
            "कारण सांगा, किंवा नंतर आठवण करून देऊ का ते सांगा."
        ),
        body_hi=(
            "क्या आपने अपनी {medication_name} की {quantity} ले ली? अगर नहीं, तो कृपया "
            "कारण बताएं, या कहें कि आपको बाद में याद दिलाया जाए।"
        ),
        variables=("quantity", "medication_name"),
    ),
    SeedItem(
        key="medication.deferral_granted",
        kind="script",
        body="No problem, I'll remind you again at {new_time}.",
        body_mr="काही हरकत नाही, मी तुम्हाला {new_time} वाजता पुन्हा आठवण करून देईन.",
        body_hi="कोई बात नहीं, मैं आपको {new_time} बजे फिर से याद दिला दूंगी।",
        variables=("new_time",),
    ),
    SeedItem(
        key="medication.deferral_declined",
        kind="script",
        body=(
            "I'm not able to move this reminder any later. Please make sure to take your "
            "{medication_name} as soon as you can, or let your care team know."
        ),
        body_mr=(
            "मी ही आठवण याहून पुढे ढकलू शकत नाही. कृपया लवकरात लवकर तुमचं {medication_name} "
            "घ्या, किंवा तुमच्या केअर टीमला कळवा."
        ),
        body_hi=(
            "मैं इस रिमाइंडर को इससे आगे नहीं टाल सकती। कृपया जल्द से जल्द अपनी {medication_name} "
            "लें, या अपनी केयर टीम को बताएं।"
        ),
        variables=("medication_name",),
    ),
)
