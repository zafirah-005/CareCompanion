"""LS-01..07: one completion-check prompt per activity kind. Phrasing differs
meaningfully enough per kind that four fixed keys beat one generic template
(unlike vitals' open-ended vital names).

LS-08: ``lifestyle.meal.prompt``'s only variable is ``diet_instruction``,
sourced solely from the patient's ``CareActivity.target`` JSON (clinician-
authored) — there is no separate "general nutrition advice" content key
anywhere in this library, so a generic tip has nothing to be selected from.
This is enforced structurally (content-library scope), the same "nothing to
select from" argument as MD-07, not a runtime guardrail function.

mr/hi wording below is machine-translated draft (see
``content_service.seed``'s module docstring for the 2026-09-09 constraint
change) — still ``draft``, and still a content-authoring dependency for
clinician/native-speaker review before ``approval_state`` moves off ``draft``.
"""

from __future__ import annotations

from content_service.seed import SeedItem

ITEMS: tuple[SeedItem, ...] = (
    SeedItem(
        key="lifestyle.meal.prompt",
        kind="question",
        body="Have you had your meal? Remember: {diet_instruction}. Did you manage it?",
        body_mr="तुम्ही जेवण केलं का? लक्षात ठेवा: {diet_instruction}. ते जमलं का?",
        body_hi="क्या आपने खाना खा लिया? याद रखें: {diet_instruction}। क्या आप ऐसा कर पाए?",
        variables=("diet_instruction",),  # LS-08: sourced only from the care plan
    ),
    SeedItem(
        key="lifestyle.hydration.prompt",
        kind="question",
        body="Have you had enough water today?",
        body_mr="आज तुम्ही पुरेसं पाणी प्यायलात का?",
        body_hi="क्या आपने आज पर्याप्त पानी पिया है?",
    ),
    SeedItem(
        key="lifestyle.activity.prompt",
        kind="question",
        body="Were you able to do your walk or activity today?",
        body_mr="आज तुम्ही चालणं किंवा व्यायाम करू शकलात का?",
        body_hi="क्या आप आज टहल पाए या अपनी गतिविधि कर पाए?",
    ),
    SeedItem(
        key="lifestyle.physiotherapy.prompt",
        kind="question",
        body="Did you complete your physiotherapy exercises today?",
        body_mr="आज तुम्ही फिजिओथेरपीचे व्यायाम पूर्ण केलेत का?",
        body_hi="क्या आपने आज अपने फिजियोथेरेपी व्यायाम पूरे किए?",
    ),
)
