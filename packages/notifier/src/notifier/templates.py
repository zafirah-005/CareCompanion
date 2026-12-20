"""Notification body text — staff/caregiver-facing, not patient dialogue.

CLAUDE.md's content-library requirement ("patient-facing text lives in the
content library, never in Python string literals") governs what the *patient*
hears on a call. This is a system-generated alert notice to a caregiver or
clinician, built from structured fields only, never model output — a plain,
deterministic formatter is the right tool, same footing as
``rules_engine.conditions`` being "data, never code": no clinical judgement is
made or implied here, just a report of what was already decided.

Takes plain values, not a ``rules_engine.Alert`` or a ``care_api`` enum — this
module has no dependency on either, so it can't accidentally compare across
two same-named-but-different severity enums.
"""

from __future__ import annotations


def render_alert_body(*, rule_id: str, severity_value: str, patient_name: str, role: str) -> str:
    del role  # not yet varied by recipient role; kept for a future per-role wording split
    urgency = "This is urgent. " if severity_value == "critical" else ""
    return (
        f"Care alert for {patient_name}: rule '{rule_id}' triggered "
        f"({severity_value} severity). {urgency}"
        f"Please check the care dashboard and respond within the acknowledgement window."
    )
