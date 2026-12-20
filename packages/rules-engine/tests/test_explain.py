"""The plain-words reason is formatting only: it describes the rule's stored
condition and echoes values frozen on the alert. It never re-evaluates."""

from __future__ import annotations

import inspect

from rules_engine.explain import explain_alert, is_draft_rule

_PAIN_8 = {"kind": "comparison", "fact": "symptoms.pain.severity", "op": "gte", "value": 8}
_SNAPSHOT = {
    "symptoms": {
        "pain": {"capture": "value", "severity": 9, "trend": "worsened", "worsening_day_count": 2}
    },
    "vitals": {"spo2": {"latest_value": 91.0, "window": {"min": 90.0, "max": 95.0}}},
    "adherence": {"missed_count_7d": 3},
}


def _comparison(fact: str, op: str, value: object) -> dict[str, object]:
    return {"kind": "comparison", "fact": fact, "op": op, "value": value}


def test_a_draft_rule_says_it_needs_sign_off_and_what_was_reported() -> None:
    reason = explain_alert(
        rule_key="draft-pain-8-or-more", condition=_PAIN_8, fact_snapshot=_SNAPSHOT
    )

    assert reason == (
        "Draft rule, needs clinician sign-off. "
        "Pain severity (out of 10) is 8 or more (reported: 9)."
    )


def test_a_signed_off_rule_has_no_draft_notice() -> None:
    reason = explain_alert(rule_key="pain-8-or-more", condition=_PAIN_8, fact_snapshot=_SNAPSHOT)

    assert reason == "Pain severity (out of 10) is 8 or more (reported: 9)."
    assert not is_draft_rule("pain-8-or-more")
    assert is_draft_rule("draft-anything")


def test_all_of_joins_with_and_and_any_of_with_or() -> None:
    rows = [
        _comparison("symptoms.pain.severity", "gte", 5),
        _comparison("symptoms.pain.severity", "lte", 7),
    ]

    all_of = explain_alert(
        rule_key="r", condition={"kind": "all_of", "conditions": rows}, fact_snapshot=_SNAPSHOT
    )
    any_of = explain_alert(
        rule_key="r", condition={"kind": "any_of", "conditions": rows}, fact_snapshot=_SNAPSHOT
    )

    assert "is 5 or more (reported: 9) and pain severity" in all_of
    assert "(reported: 9) or pain severity (out of 10) is 7 or less" in any_of


def test_worse_on_consecutive_calls_reads_naturally() -> None:
    condition = _comparison("symptoms.pain.worsening_day_count", "gte", 2)

    assert explain_alert(rule_key="r", condition=condition, fact_snapshot=_SNAPSHOT) == (
        "Number of calls in a row where pain was reported worse is 2 or more (reported: 2)."
    )


def test_a_not_wrapper_and_the_in_operator_are_described() -> None:
    condition = {
        "kind": "not",
        "condition": _comparison("symptoms.pain.trend", "in", ["new", "worsened"]),
    }

    assert explain_alert(rule_key="r", condition=condition, fact_snapshot=_SNAPSHOT) == (
        "It is not the case that pain compared with last time is one of new, worsened "
        "(reported: worsened)."
    )


def test_every_comparison_word_has_wording() -> None:
    def reason(op: str, value: object) -> str:
        return explain_alert(
            rule_key="r",
            condition=_comparison("adherence.missed_count_7d", op, value),
            fact_snapshot=_SNAPSHOT,
        )

    assert reason("gt", 1) == "Doses missed in the last 7 days is more than 1 (reported: 3)."
    assert reason("lt", 5) == "Doses missed in the last 7 days is less than 5 (reported: 3)."
    assert reason("eq", 3) == "Doses missed in the last 7 days is 3 (reported: 3)."
    assert reason("ne", 3) == "Doses missed in the last 7 days is not 3 (reported: 3)."
    assert reason("weird", 3) == "Doses missed in the last 7 days weird 3 (reported: 3)."


def test_a_missing_snapshot_value_is_left_out_not_guessed() -> None:
    condition = _comparison("symptoms.cough.severity", "gte", 4)

    assert explain_alert(rule_key="r", condition=condition, fact_snapshot=_SNAPSHOT) == (
        "Cough severity (out of 10) is 4 or more."
    )


def test_capture_and_vital_window_facts_are_labelled_and_looked_up() -> None:
    capture = _comparison("symptoms.pain.capture", "eq", "value")
    window = _comparison("vitals.spo2.window_min", "lt", 92)

    assert explain_alert(rule_key="r", condition=capture, fact_snapshot=_SNAPSHOT) == (
        "Whether pain was answered is value (reported: value)."
    )
    assert explain_alert(rule_key="r", condition=window, fact_snapshot=_SNAPSHOT) == (
        "Vitals spo2 window min is less than 92 (reported: 90.0)."
    )


def test_a_malformed_tree_still_gives_a_sentence() -> None:
    assert explain_alert(rule_key="r", condition={"kind": "all_of"}, fact_snapshot={}) == (
        "The rule's condition is met."
    )
    assert explain_alert(rule_key="r", condition={"kind": "not"}, fact_snapshot={}) == (
        "It is not the case that ?."
    )


def test_vital_and_other_fixed_labels_read_naturally() -> None:
    snapshot = {"vitals": {"temperature_c": {"latest_value": 38.4}, "spo2": {"latest_value": 91}}}

    def reason(fact: str, op: str, value: object) -> str:
        return explain_alert(
            rule_key="r", condition=_comparison(fact, op, value), fact_snapshot=snapshot
        )

    assert reason("vitals.temperature_c.latest_value", "gte", 38.0) == (
        "Latest temperature (degrees C) reading is 38.0 or more (reported: 38.4)."
    )
    assert reason("vitals.spo2.latest_value", "lt", 92) == (
        "Latest spo2 reading is less than 92 (reported: 91)."
    )
    assert reason("adherence.taken_streak_days", "lt", 3) == (
        "Days in a row with every dose taken is less than 3."
    )
    assert reason("contact.consecutive_failures", "gte", 3) == (
        "Calls in a row that were not answered is 3 or more."
    )
    assert reason("symptoms.chest_pain.severity", "gte", 1) == (
        "Chest pain severity (out of 10) is 1 or more."
    )


def test_the_reason_is_pure_formatting_with_no_clock_or_thresholds_as_inputs() -> None:
    """Layer 2/3 boundary (CLAUDE.md): the reason only describes the stored rule and
    echoes values frozen on the alert. It must never re-evaluate a threshold, so its
    inputs are exactly the rule key, the stored condition and the frozen snapshot -
    no clock, no config - and the same inputs always give the same text."""
    assert set(inspect.signature(explain_alert).parameters) == {
        "rule_key",
        "condition",
        "fact_snapshot",
    }
    first = explain_alert(rule_key="r", condition=_PAIN_8, fact_snapshot=_SNAPSHOT)
    assert first == explain_alert(rule_key="r", condition=_PAIN_8, fact_snapshot=_SNAPSHOT)


def test_the_reason_echoes_the_frozen_value_even_when_it_would_not_match() -> None:
    """It describes the rule and quotes the snapshot; it does not decide. A snapshot
    that would not satisfy the rule is quoted as-is, never corrected or hidden."""
    snapshot = {"symptoms": {"pain": {"severity": 2}}}

    assert explain_alert(rule_key="r", condition=_PAIN_8, fact_snapshot=snapshot) == (
        "Pain severity (out of 10) is 8 or more (reported: 2)."
    )
