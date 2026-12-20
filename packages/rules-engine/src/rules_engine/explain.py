"""Say, in plain words, why an alert exists.

Layer 2 (expression), not layer 3 (decision): the rules engine already decided
this alert should exist. This module only *describes* the rule's stored
condition and echoes values frozen onto the alert at trigger time (ES-05). It
never compares a value against a threshold, takes no clock and reads no
configuration, so its output is a pure function of its three inputs.

Rules whose key starts with ``draft-`` have not been signed off by a
clinician; the reason says so.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

DRAFT_KEY_PREFIX = "draft-"
DRAFT_NOTICE = "Draft rule, needs clinician sign-off."

_OP_WORDS = {
    "gte": "is {v} or more",
    "lte": "is {v} or less",
    "gt": "is more than {v}",
    "lt": "is less than {v}",
    "eq": "is {v}",
    "ne": "is not {v}",
    "in": "is one of {v}",
}

_SYMPTOM_SEVERITY = re.compile(r"^symptoms\.([^.]+)\.severity$")
_SYMPTOM_WORSE = re.compile(r"^symptoms\.([^.]+)\.worsening_day_count$")
_SYMPTOM_TREND = re.compile(r"^symptoms\.([^.]+)\.trend$")
_SYMPTOM_CAPTURE = re.compile(r"^symptoms\.([^.]+)\.capture$")
_VITAL_LATEST = re.compile(r"^vitals\.([^.]+)\.latest_value$")

_FIXED_LABELS = {
    "adherence.missed_count_7d": "doses missed in the last 7 days",
    "adherence.missed_count_30d": "doses missed in the last 30 days",
    "adherence.taken_streak_days": "days in a row with every dose taken",
    "contact.consecutive_failures": "calls in a row that were not answered",
}


def is_draft_rule(rule_key: str) -> bool:
    return rule_key.startswith(DRAFT_KEY_PREFIX)


def explain_alert(
    *, rule_key: str, condition: Mapping[str, object], fact_snapshot: Mapping[str, object]
) -> str:
    """e.g. ``"Draft rule, needs clinician sign-off. Pain severity (out of 10)
    is 8 or more (reported: 9)."``"""
    sentence = _sentence(_describe(condition, fact_snapshot))
    return f"{DRAFT_NOTICE} {sentence}" if is_draft_rule(rule_key) else sentence


def _sentence(text: str) -> str:
    text = text[:1].upper() + text[1:]
    return text if text.endswith(".") else text + "."


def _describe(node: Mapping[str, object], snapshot: Mapping[str, object]) -> str:
    kind = node.get("kind")
    if kind == "comparison":
        return _describe_comparison(node, snapshot)
    if kind == "not":
        inner = node.get("condition")
        inner_text = _describe(inner, snapshot) if isinstance(inner, Mapping) else "?"
        return f"it is not the case that {inner_text}"
    children = node.get("conditions")
    parts = (
        [_describe(c, snapshot) for c in children if isinstance(c, Mapping)]
        if isinstance(children, list)
        else []
    )
    return (" and " if kind == "all_of" else " or ").join(parts) or "the rule's condition is met"


def _describe_comparison(node: Mapping[str, object], snapshot: Mapping[str, object]) -> str:
    path = str(node.get("fact", ""))
    op = str(node.get("op", ""))
    value = node.get("value")
    shown = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
    wording = _OP_WORDS.get(op, f"{op} {{v}}").format(v=shown)
    observed = _observed(snapshot, path)
    seen = f" (reported: {observed})" if observed is not None else ""
    return f"{_label(path)} {wording}{seen}"


def _label(path: str) -> str:
    if match := _SYMPTOM_SEVERITY.match(path):
        return f"{_words(match[1])} severity (out of 10)"
    if match := _SYMPTOM_WORSE.match(path):
        return f"number of calls in a row where {_words(match[1])} was reported worse"
    if match := _SYMPTOM_TREND.match(path):
        return f"{_words(match[1])} compared with last time"
    if match := _SYMPTOM_CAPTURE.match(path):
        return f"whether {_words(match[1])} was answered"
    if match := _VITAL_LATEST.match(path):
        return f"latest {_vital_words(match[1])} reading"
    if path in _FIXED_LABELS:
        return _FIXED_LABELS[path]
    return path.replace("_", " ").replace(".", " ")


def _words(name: str) -> str:
    return name.replace("_", " ")


def _vital_words(name: str) -> str:
    """``temperature_c`` -> ``temperature (degrees C)``."""
    return _words(name.removesuffix("_c")) + (" (degrees C)" if name.endswith("_c") else "")


def _observed(snapshot: Mapping[str, object], path: str) -> object | None:
    """The value the alert's frozen snapshot holds for this fact path, if any."""
    segments = path.split(".")
    if len(segments) == 3 and segments[0] == "vitals" and segments[2].startswith("window_"):
        segments = [segments[0], segments[1], "window", segments[2].removeprefix("window_")]
    node: object = snapshot
    for segment in segments:
        if not isinstance(node, Mapping) or segment not in node:
            return None
        node = node[segment]
    return node
