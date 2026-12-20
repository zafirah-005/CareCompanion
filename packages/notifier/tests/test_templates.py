from __future__ import annotations

from notifier.templates import render_alert_body


def test_critical_severity_gets_an_urgency_prefix() -> None:
    body = render_alert_body(
        rule_id="breathlessness-worsening",
        severity_value="critical",
        patient_name="Asha Patil",
        role="caregiver",
    )
    assert "urgent" in body.lower()
    assert "Asha Patil" in body
    assert "breathlessness-worsening" in body


def test_non_critical_severity_has_no_urgency_prefix() -> None:
    body = render_alert_body(
        rule_id="adherence-drop",
        severity_value="medium",
        patient_name="Asha Patil",
        role="caregiver",
    )
    assert "urgent" not in body.lower()
