"""The draft rule pack is data in the engine's own condition format and every rule
is labelled draft. These tests do not judge the clinical thresholds (the pack is
"draft, needs clinician sign-off"); they check the pack is well formed."""

from __future__ import annotations

from rules_engine import AlertSeverity
from rules_engine.draft_pack import DRAFT_RULES
from rules_engine.explain import DRAFT_NOTICE, explain_alert
from rules_engine.serialization import condition_from_dict, condition_to_dict

#: The things the brief asks the pack to cover.
_COVERED = (
    "pain",
    "breathlessness",
    "fever",
    "missed-doses",
    "swelling",
    "bleeding",
    "chest-pain",
    "dizziness",
)


def test_rule_keys_are_unique_and_all_labelled_draft() -> None:
    keys = [rule.rule_key for rule in DRAFT_RULES]

    assert len(keys) == len(set(keys))
    assert all(key.startswith("draft-") for key in keys)


def test_every_red_flag_area_has_a_rule() -> None:
    for area in _COVERED:
        assert any(area in rule.rule_key for rule in DRAFT_RULES), area


def test_every_rule_is_valid_engine_data_that_round_trips() -> None:
    for rule in DRAFT_RULES:
        tree = condition_from_dict(rule.condition)
        assert condition_to_dict(tree) == rule.condition, rule.rule_key
        assert AlertSeverity(rule.severity)
        assert rule.sla_minutes > 0
        assert rule.pathway, rule.rule_key


def test_every_rule_has_a_plain_words_reason_that_says_it_is_a_draft() -> None:
    for rule in DRAFT_RULES:
        reason = explain_alert(rule_key=rule.rule_key, condition=rule.condition, fact_snapshot={})

        assert reason.startswith(DRAFT_NOTICE), rule.rule_key
        assert len(reason) > len(DRAFT_NOTICE) + 10, rule.rule_key
