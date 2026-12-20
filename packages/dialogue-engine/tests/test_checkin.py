from __future__ import annotations

import pytest

from dialogue_engine.checkin import (
    CheckInKind,
    SymptomSpec,
    SymptomTrend,
    build_checkin,
    build_evening_checkin,
    build_morning_checkin,
    classify_trend,
    missed_checkin,
    observe_checkin,
    reported_symptom,
    severity_node_id,
)
from dialogue_engine.engine import advance
from dialogue_engine.extraction import Extracted, FakeSlotExtractor, NotUnderstood, Refused
from dialogue_engine.graph import Graph, GraphError
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.state import CaptureState, DialogueState, SlotRecord, start
from dialogue_engine.validators import ValidationFailed, ValidationOk

_PAIN = SymptomSpec(symptom="pain", severity_prompt_key="symptom.pain.severity_0_10", ask_order=1)
_BREATH = SymptomSpec(
    symptom="breathlessness",
    severity_prompt_key="symptom.breathlessness.severity_0_10",
    ask_order=2,
)


def _drive(graph: Graph, answers: list[tuple[str, object]]) -> DialogueState:
    """Walk ``graph`` from the start, feeding one scripted extraction result per
    turn. Re-asks are just extra entries for the same node."""
    state = start(graph, language=SupportedLanguage.ENGLISH)
    for utterance, result in answers:
        state = advance(
            state,
            utterance=utterance,
            extractor=FakeSlotExtractor([result]),  # type: ignore[list-item]
        ).state
    return state


def _value_turn(node_id: str, value: object) -> SlotRecord:
    return SlotRecord(
        node_id=node_id,
        slot=node_id,
        raw_utterance="whatever",
        normalised_value=value,  # type: ignore[arg-type]
        capture=CaptureState.VALUE,
        reask_count=0,
        terminal=True,
    )


# --------------------------------------------------------------------------- #
# build_checkin / the two convenience builders
# --------------------------------------------------------------------------- #


def test_morning_checkin_asks_wellbeing_then_symptoms_in_ask_order_then_the_open_probe() -> None:
    graph = build_morning_checkin([_BREATH, _PAIN])  # deliberately out of order

    order: list[str] = []
    node_id: str | None = graph.start_node_id
    while node_id is not None:
        order.append(node_id)
        node_id = graph.nodes[node_id].next_node_id

    assert order == [
        "wellbeing",
        "symptom.pain.severity",
        "symptom.breathlessness.severity",
        "symptom.other",
    ]


def test_wellbeing_node_carries_the_morning_prompt_key() -> None:
    graph = build_morning_checkin([_PAIN])

    assert graph.nodes["wellbeing"].prompt_key == "checkin.wellbeing.morning"


def test_evening_checkin_uses_the_evening_wellbeing_prompt_key() -> None:
    graph = build_evening_checkin([_PAIN])

    assert graph.nodes["wellbeing"].prompt_key == "checkin.wellbeing.evening"


def test_a_symptom_node_uses_its_approved_prompt_key() -> None:
    graph = build_morning_checkin([_PAIN])

    assert graph.nodes["symptom.pain.severity"].prompt_key == "symptom.pain.severity_0_10"


def test_the_open_probe_can_be_switched_off() -> None:
    graph = build_checkin(
        CheckInKind.MORNING, [_PAIN], wellbeing_prompt_key="k", ask_other_symptoms=False
    )

    assert set(graph.nodes) == {"wellbeing", "symptom.pain.severity"}


def test_an_empty_symptom_set_still_asks_wellbeing_and_the_open_probe() -> None:
    graph = build_morning_checkin([])

    assert set(graph.nodes) == {"wellbeing", "symptom.other"}
    assert graph.nodes["wellbeing"].next_node_id == "symptom.other"


def test_a_symptom_configured_twice_is_rejected() -> None:
    dupe = SymptomSpec(symptom="pain", severity_prompt_key="other", ask_order=9)

    with pytest.raises(GraphError, match="pain"):
        build_morning_checkin([_PAIN, dupe])


def test_the_severity_node_validates_against_the_approved_scale_bounds() -> None:
    mood = SymptomSpec(
        symptom="mood", severity_prompt_key="k", ask_order=1, scale_min=1, scale_max=5
    )
    graph = build_checkin(CheckInKind.MORNING, [mood], wellbeing_prompt_key="k")
    validator = graph.nodes["symptom.mood.severity"].validator

    assert validator(3) == ValidationOk(normalised_value=3)
    assert isinstance(validator(0), ValidationFailed)
    assert isinstance(validator(6), ValidationFailed)


# --------------------------------------------------------------------------- #
# reported_symptom — the open-probe validator
# --------------------------------------------------------------------------- #


class TestReportedSymptom:
    def test_false_means_nothing_to_add(self) -> None:
        assert reported_symptom()(False) == ValidationOk(normalised_value={"reported": False})

    def test_a_named_symptom_with_the_patients_words_is_kept_verbatim(self) -> None:
        result = reported_symptom()(
            {"symptom": "  nausea  ", "verbatim": "  I feel sick in the stomach  "}
        )

        assert result == ValidationOk(
            normalised_value={
                "reported": True,
                "symptom": "nausea",
                "verbatim": "I feel sick in the stomach",
            }
        )

    def test_a_symptom_without_the_patients_words_is_rejected(self) -> None:
        assert isinstance(reported_symptom()({"symptom": "nausea"}), ValidationFailed)

    def test_words_without_a_named_symptom_are_rejected(self) -> None:
        assert isinstance(reported_symptom()({"verbatim": "I feel sick"}), ValidationFailed)

    def test_a_blank_symptom_name_is_rejected(self) -> None:
        assert isinstance(
            reported_symptom()({"symptom": "   ", "verbatim": "something"}), ValidationFailed
        )

    def test_a_bare_string_is_rejected(self) -> None:
        assert isinstance(reported_symptom()("my stomach hurts"), ValidationFailed)

    def test_true_without_detail_is_rejected(self) -> None:
        assert isinstance(reported_symptom()(True), ValidationFailed)


# --------------------------------------------------------------------------- #
# classify_trend — the deterministic previous-day comparison (CI-03)
# --------------------------------------------------------------------------- #


class TestClassifyTrend:
    def test_a_lower_severity_than_yesterday_is_improved(self) -> None:
        assert classify_trend(current=3, previous=5) is SymptomTrend.IMPROVED

    def test_a_higher_severity_than_yesterday_is_worsened(self) -> None:
        assert classify_trend(current=7, previous=5) is SymptomTrend.WORSENED

    def test_the_same_severity_is_unchanged(self) -> None:
        assert classify_trend(current=5, previous=5) is SymptomTrend.UNCHANGED

    def test_no_reading_today_is_unknown_not_unchanged(self) -> None:
        assert classify_trend(current=None, previous=5) is SymptomTrend.UNKNOWN

    def test_no_reading_yesterday_is_unknown(self) -> None:
        assert classify_trend(current=5, previous=None) is SymptomTrend.UNKNOWN


# --------------------------------------------------------------------------- #
# observe_checkin — reading a walked dialogue into persistable observations
# --------------------------------------------------------------------------- #


def test_a_full_morning_checkin_captures_severities_trends_and_a_new_symptom() -> None:
    graph = build_morning_checkin([_PAIN, _BREATH])
    state = _drive(
        graph,
        [
            ("a bit tired", Extracted(value="a bit tired")),
            ("three", Extracted(value=3)),
            ("about six", Extracted(value=6)),
            (
                "my stomach is upset",
                Extracted(value={"symptom": "nausea", "verbatim": "my stomach is upset"}),
            ),
        ],
    )

    obs = observe_checkin(
        state,
        kind=CheckInKind.MORNING,
        symptoms=[_PAIN, _BREATH],
        previous_severity={"pain": 5, "breathlessness": 4},
    )

    assert obs.completed is True
    assert obs.kind is CheckInKind.MORNING
    assert obs.wellbeing is not None
    assert obs.wellbeing.normalised_value == "a bit tired"

    pain, breath, nausea = obs.symptoms
    assert (pain.symptom, pain.capture, pain.severity, pain.trend) == (
        "pain",
        CaptureState.VALUE,
        3,
        SymptomTrend.IMPROVED,
    )
    assert (breath.severity, breath.trend) == (6, SymptomTrend.WORSENED)
    assert breath.scale_id == "nrs_0_10"

    assert nausea.is_configured is False
    assert nausea.capture is CaptureState.VALUE
    assert nausea.severity is None
    assert nausea.trend is SymptomTrend.NEW
    assert nausea.verbatim == "my stomach is upset"
    assert nausea.scale_id is None


def test_without_a_previous_day_a_captured_severity_has_no_trend() -> None:
    graph = build_morning_checkin([_PAIN])
    state = _drive(
        graph,
        [
            ("ok", Extracted(value="ok")),
            ("four", Extracted(value=4)),
            ("no", Extracted(value=False)),
        ],
    )

    obs = observe_checkin(state, kind=CheckInKind.MORNING, symptoms=[_PAIN])

    (pain,) = obs.symptoms
    assert pain.severity == 4
    assert pain.trend is SymptomTrend.UNKNOWN


def test_an_equal_reading_is_reported_unchanged() -> None:
    graph = build_morning_checkin([_PAIN])
    state = _drive(
        graph,
        [
            ("ok", Extracted(value="ok")),
            ("three", Extracted(value=3)),
            ("nothing else", Extracted(value=False)),
        ],
    )

    obs = observe_checkin(
        state, kind=CheckInKind.MORNING, symptoms=[_PAIN], previous_severity={"pain": 3}
    )

    assert obs.symptoms[0].trend is SymptomTrend.UNCHANGED


def test_the_patient_reporting_nothing_else_adds_no_symptom() -> None:
    graph = build_morning_checkin([_PAIN])
    state = _drive(
        graph,
        [
            ("ok", Extracted(value="ok")),
            ("two", Extracted(value=2)),
            ("no, nothing else", Extracted(value=False)),
        ],
    )

    obs = observe_checkin(state, kind=CheckInKind.MORNING, symptoms=[_PAIN])

    assert obs.completed is True
    assert [o.symptom for o in obs.symptoms] == ["pain"]


def test_a_refused_symptom_is_a_three_state_fact_not_a_zero() -> None:
    graph = build_morning_checkin([_PAIN])
    state = _drive(
        graph,
        [
            ("ok", Extracted(value="ok")),
            ("rather not", Refused()),
            ("no", Extracted(value=False)),
        ],
    )

    obs = observe_checkin(
        state, kind=CheckInKind.MORNING, symptoms=[_PAIN], previous_severity={"pain": 2}
    )

    (pain,) = obs.symptoms
    assert pain.capture is CaptureState.REFUSED
    assert pain.severity is None
    assert pain.trend is SymptomTrend.UNKNOWN


def test_a_symptom_lost_to_repeated_reasks_is_not_captured() -> None:
    graph = build_morning_checkin([_PAIN])
    state = _drive(
        graph,
        [
            ("ok", Extracted(value="ok")),
            ("mmm", NotUnderstood()),
            ("errr", NotUnderstood()),
            ("still no", NotUnderstood()),
            ("no", Extracted(value=False)),
        ],
    )

    obs = observe_checkin(state, kind=CheckInKind.MORNING, symptoms=[_PAIN])

    (pain,) = obs.symptoms
    assert pain.capture is CaptureState.NOT_CAPTURED
    assert pain.severity is None


def test_the_open_probe_lost_to_reasks_adds_no_symptom() -> None:
    graph = build_morning_checkin([_PAIN])
    state = _drive(
        graph,
        [
            ("ok", Extracted(value="ok")),
            ("two", Extracted(value=2)),
            ("what?", NotUnderstood()),
            ("huh?", NotUnderstood()),
        ],
    )

    obs = observe_checkin(state, kind=CheckInKind.MORNING, symptoms=[_PAIN])

    assert obs.completed is True
    assert [o.symptom for o in obs.symptoms] == ["pain"]


def test_a_call_that_dropped_mid_checkin_records_the_unreached_symptoms_not_captured() -> None:
    graph = build_morning_checkin([_PAIN, _BREATH])
    # Answered the opener, then a single not-understood on pain, then the line
    # dropped — pain has only an in-progress turn, breathlessness none at all.
    state = _drive(
        graph,
        [
            ("tired", Extracted(value="tired")),
            ("hello?", NotUnderstood()),
        ],
    )
    assert state.current_node_id == "symptom.pain.severity"

    obs = observe_checkin(state, kind=CheckInKind.MORNING, symptoms=[_PAIN, _BREATH])

    assert obs.completed is False
    assert obs.wellbeing is not None
    assert [(o.symptom, o.capture) for o in obs.symptoms] == [
        ("pain", CaptureState.NOT_CAPTURED),
        ("breathlessness", CaptureState.NOT_CAPTURED),
    ]
    assert all(o.trend is SymptomTrend.UNKNOWN for o in obs.symptoms)


def test_observations_follow_ask_order_regardless_of_the_spec_list_order() -> None:
    graph = build_morning_checkin([_PAIN, _BREATH])
    state = _drive(
        graph,
        [
            ("ok", Extracted(value="ok")),
            ("one", Extracted(value=1)),
            ("two", Extracted(value=2)),
            ("no", Extracted(value=False)),
        ],
    )

    obs = observe_checkin(state, kind=CheckInKind.MORNING, symptoms=[_BREATH, _PAIN])

    assert [o.symptom for o in obs.symptoms] == ["pain", "breathlessness"]


def test_a_persisted_value_turn_with_a_non_numeric_payload_is_not_trusted_as_a_reading() -> None:
    # Only reachable from a hand-assembled history (the graph validator is
    # integer_range): a VALUE turn whose payload is not a whole number must not
    # become a severity — the three-state contract wins.
    graph = build_morning_checkin([_PAIN])
    state = DialogueState(
        graph=graph,
        current_node_id=None,
        current_reask_count=0,
        history=(_value_turn("symptom.pain.severity", "lots of pain"),),
        language=SupportedLanguage.ENGLISH,
    )

    obs = observe_checkin(state, kind=CheckInKind.MORNING, symptoms=[_PAIN])

    (pain,) = obs.symptoms
    assert pain.capture is CaptureState.NOT_CAPTURED
    assert pain.severity is None


def test_a_persisted_value_turn_holding_a_bool_is_not_read_as_zero_or_one() -> None:
    graph = build_morning_checkin([_PAIN])
    state = DialogueState(
        graph=graph,
        current_node_id=None,
        current_reask_count=0,
        history=(_value_turn("symptom.pain.severity", True),),
        language=SupportedLanguage.ENGLISH,
    )

    obs = observe_checkin(state, kind=CheckInKind.MORNING, symptoms=[_PAIN])

    assert obs.symptoms[0].capture is CaptureState.NOT_CAPTURED


def test_a_malformed_open_probe_payload_adds_no_new_symptom() -> None:
    graph = build_morning_checkin([_PAIN])
    state = DialogueState(
        graph=graph,
        current_node_id=None,
        current_reask_count=0,
        history=(
            _value_turn("symptom.pain.severity", 2),
            _value_turn("symptom.other", {"reported": True}),
        ),
        language=SupportedLanguage.ENGLISH,
    )

    obs = observe_checkin(state, kind=CheckInKind.MORNING, symptoms=[_PAIN])

    assert [o.symptom for o in obs.symptoms] == ["pain"]


# --------------------------------------------------------------------------- #
# missed_checkin — the missed-check-in path
# --------------------------------------------------------------------------- #


def test_a_missed_checkin_records_every_configured_symptom_not_captured() -> None:
    obs = missed_checkin(CheckInKind.EVENING, [_BREATH, _PAIN])

    assert obs.kind is CheckInKind.EVENING
    assert obs.completed is False
    assert obs.wellbeing is None
    assert [(o.symptom, o.capture, o.trend) for o in obs.symptoms] == [
        ("pain", CaptureState.NOT_CAPTURED, SymptomTrend.UNKNOWN),
        ("breathlessness", CaptureState.NOT_CAPTURED, SymptomTrend.UNKNOWN),
    ]
    assert all(o.is_configured and o.severity is None for o in obs.symptoms)
    assert obs.symptoms[0].scale_id == "nrs_0_10"


def test_a_missed_checkin_with_no_configured_symptoms_is_empty() -> None:
    obs = missed_checkin(CheckInKind.MORNING, [])

    assert obs.symptoms == ()
    assert obs.completed is False


def test_check_in_kind_values_match_the_call_purpose_column() -> None:
    assert CheckInKind.MORNING == "morning_checkin"
    assert CheckInKind.EVENING == "evening_checkin"


def test_severity_node_id_is_stable() -> None:
    assert severity_node_id("pain") == "symptom.pain.severity"
