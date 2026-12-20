"""VT-01: the vitals capture question and its read-back confirmation.

``vitals.capture`` is templated generically across every possible vital —
``VitalsConfig.vital`` is clinician-entered free text, not a fixed set, so one
generic key beats one per vital name.

mr/hi wording below is machine-translated draft (see
``content_service.seed``'s module docstring for the 2026-09-09 constraint
change) — still ``draft``, and still a content-authoring dependency for
clinician/native-speaker review before ``approval_state`` moves off ``draft``.
"""

from __future__ import annotations

from content_service.seed import SeedItem

ITEMS: tuple[SeedItem, ...] = (
    SeedItem(
        key="vitals.capture",
        kind="question",
        body="What is your {vital_name} today, in {unit}?",
        body_mr="आज तुमचं {vital_name} किती आहे, {unit} मध्ये?",
        body_hi="आज आपका {vital_name} कितना है, {unit} में?",
        variables=("vital_name", "unit"),
    ),
    SeedItem(
        key="vitals.confirm_readback",
        kind="question",
        body="I heard {value} {unit} — is that right?",
        body_mr="मी ऐकलं {value} {unit} — हे बरोबर आहे का?",
        body_hi="मैंने सुना {value} {unit} — क्या यह सही है?",
        variables=("value", "unit"),
    ),
)
