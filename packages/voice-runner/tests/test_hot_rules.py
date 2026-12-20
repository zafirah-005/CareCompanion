"""ES-03: the in-call hot path — a red-flag rule fires synchronously on the
slot write that breaches it, the approved emergency script plays verbatim,
a critical alert is raised, and the call ends before the normal closing.
"""

from __future__ import annotations

import asyncio
import datetime
import uuid
from collections.abc import Sequence

import pytest
from pipecat.frames.frames import ErrorFrame, Frame, TranscriptionFrame, TTSSpeakFrame
from pipecat.tests.utils import run_test
from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import AlertSeverity, AlertState, RuleScopeKind
from care_api.db.models import Alert, ContentItem, ContentVersion
from care_api.schemas.rules import RuleVersionCreate
from care_api.services.rules import create_rule_version
from dialogue_engine.checkin import SymptomSpec
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.state import CaptureState as DialogueCaptureState
from dialogue_engine.state import SlotRecord
from voice_runner.dialogue import DialogueGraphProcessor
from voice_runner.extraction import HeuristicSlotExtractor
from voice_runner.hot_rules import (
    check_hot_rules_on_symptom,
    severity_from_normalised_value,
    symptom_from_severity_node_id,
)

_EMERGENCY_KEY = "emergency.chest_pain"
_START_TIMEOUT = 10.0
_SYMPTOMS: tuple[SymptomSpec, ...] = (
    SymptomSpec(symptom="pain", severity_prompt_key="symptom.pain.severity_0_10", ask_order=1),
    SymptomSpec(
        symptom="breathlessness",
        severity_prompt_key="symptom.breathlessness.severity_0_10",
        ask_order=2,
    ),
)


async def _noop_set_language(language: SupportedLanguage) -> None:
    del language


def _build_processor(
    db_session: Session, call_id: uuid.UUID, patient_id: uuid.UUID
) -> DialogueGraphProcessor:
    return DialogueGraphProcessor(
        session=db_session,
        call_id=call_id,
        patient_id=patient_id,
        symptoms=_SYMPTOMS,
        initial_language=SupportedLanguage.ENGLISH,
        extractor=HeuristicSlotExtractor(),
        environment="development",
        allow_draft_content=True,
        set_language=_noop_set_language,
    )


def _run(processor: DialogueGraphProcessor, frames_to_send: Sequence[Frame]) -> list[Frame]:
    async def scenario() -> list[Frame]:
        down, _up = await run_test(
            processor, frames_to_send=list(frames_to_send), start_timeout=_START_TIMEOUT
        )
        return list(down)

    return asyncio.run(scenario())


def _hot_rule(*, threshold: int = 8) -> RuleVersionCreate:
    return RuleVersionCreate(
        rule_key="breathlessness-worsening",
        scope_kind=RuleScopeKind.GLOBAL,
        condition={
            "kind": "comparison",
            "fact": "symptoms.breathlessness.severity",
            "op": "gte",
            "value": threshold,
        },
        severity=AlertSeverity.CRITICAL,
        sla_minutes=30,
        pathway=["caregiver", "treating_doctor"],
        hot=True,
        emergency_content_key=_EMERGENCY_KEY,
    )


def test_hot_hit_speaks_the_emergency_script_raises_a_critical_alert_and_ends_the_call(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    call_id, patient_id = seeded_call
    create_rule_version(db_session, _hot_rule(), actor_user_id=None)
    processor = _build_processor(db_session, call_id, patient_id)

    down = _run(
        processor,
        frames_to_send=[
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),  # language handshake
            TranscriptionFrame("I am okay", "", "2026-01-01T00:00:01Z", None),  # wellbeing
            TranscriptionFrame("seven", "", "2026-01-01T00:00:02Z", None),  # pain severity
            TranscriptionFrame("9", "", "2026-01-01T00:00:03Z", None),  # breathlessness -> hot
        ],
    )

    tts_texts = [f.text for f in down if isinstance(f, TTSSpeakFrame)]
    assert tts_texts[-1].startswith("This sounds like it could be a medical emergency.")
    # No normal closing after the emergency script — the call ended early.
    assert "Thank you for talking with me today" not in tts_texts[-1]
    assert not any(isinstance(f, ErrorFrame) for f in down)

    alert = db_session.execute(select(Alert).where(Alert.patient_id == patient_id)).scalar_one()
    assert alert.severity is AlertSeverity.CRITICAL
    assert alert.state is AlertState.OPEN
    assert alert.triggered_by_call_id == call_id


def test_below_threshold_does_not_fire_and_the_call_completes_normally(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    call_id, patient_id = seeded_call
    create_rule_version(db_session, _hot_rule(), actor_user_id=None)
    processor = _build_processor(db_session, call_id, patient_id)

    down = _run(
        processor,
        frames_to_send=[
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),
            TranscriptionFrame("I am okay", "", "2026-01-01T00:00:01Z", None),
            TranscriptionFrame("seven", "", "2026-01-01T00:00:02Z", None),
            TranscriptionFrame("2", "", "2026-01-01T00:00:03Z", None),  # below the threshold
        ],
    )

    tts_texts = [f.text for f in down if isinstance(f, TTSSpeakFrame)]
    assert (
        tts_texts[-1]
        == "Thank you for talking with me today. Take care, and we will call again soon."
    )
    assert db_session.execute(select(Alert)).scalars().all() == []


def test_no_hot_rule_configured_never_fires(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    call_id, patient_id = seeded_call
    processor = _build_processor(db_session, call_id, patient_id)

    down = _run(
        processor,
        frames_to_send=[
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),
            TranscriptionFrame("I am okay", "", "2026-01-01T00:00:01Z", None),
            TranscriptionFrame("seven", "", "2026-01-01T00:00:02Z", None),
            TranscriptionFrame("9", "", "2026-01-01T00:00:03Z", None),
        ],
    )

    tts_texts = [f.text for f in down if isinstance(f, TTSSpeakFrame)]
    assert (
        tts_texts[-1]
        == "Thank you for talking with me today. Take care, and we will call again soon."
    )
    assert db_session.execute(select(Alert)).scalars().all() == []


def test_missing_emergency_content_ends_the_call_with_an_error_instead_of_guessing(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    call_id, patient_id = seeded_call
    create_rule_version(db_session, _hot_rule(), actor_user_id=None)
    item = db_session.execute(
        select(ContentItem).where(ContentItem.key == _EMERGENCY_KEY)
    ).scalar_one()
    db_session.execute(
        ContentVersion.__table__.delete().where(ContentVersion.content_id == item.id)
    )
    db_session.commit()
    processor = _build_processor(db_session, call_id, patient_id)

    down = _run(
        processor,
        frames_to_send=[
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),
            TranscriptionFrame("I am okay", "", "2026-01-01T00:00:01Z", None),
            TranscriptionFrame("seven", "", "2026-01-01T00:00:02Z", None),
            TranscriptionFrame("9", "", "2026-01-01T00:00:03Z", None),
        ],
    )

    assert any(isinstance(f, ErrorFrame) for f in down)
    # No alert without a played script — the whole hot action failed loudly,
    # not partially (no half-finished escalation).
    assert db_session.execute(select(Alert)).scalars().all() == []


def test_check_hot_rules_ignores_a_matching_but_non_hot_rule(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    _call_id, patient_id = seeded_call
    create_rule_version(
        db_session,
        _hot_rule().model_copy(update={"hot": False, "emergency_content_key": None}),
        actor_user_id=None,
    )

    hit = check_hot_rules_on_symptom(
        db_session,
        patient_id=patient_id,
        symptom="breathlessness",
        severity=9,
        now=datetime.datetime(2030, 1, 1, tzinfo=datetime.UTC),
    )
    assert hit is None


def test_check_hot_rules_ignored_when_the_slot_value_is_not_an_int(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    """A hand-assembled record — the real graph's ``integer_range`` validator
    never produces a VALUE turn with a non-int payload, same reasoning
    dialogue-engine's own tests give for their analogous defensive branches."""
    call_id, patient_id = seeded_call
    create_rule_version(db_session, _hot_rule(), actor_user_id=None)
    processor = _build_processor(db_session, call_id, patient_id)

    record = SlotRecord(
        node_id="symptom.breathlessness.severity",
        slot="symptom.breathlessness.severity",
        raw_utterance="nine",
        normalised_value="nine",
        capture=DialogueCaptureState.VALUE,
        reask_count=0,
        terminal=True,
    )
    fired = asyncio.run(processor._check_hot_rules(record))
    assert fired is False


@pytest.mark.parametrize(
    ("node_id", "expected"),
    [
        ("symptom.breathlessness.severity", "breathlessness"),
        ("symptom.pain.severity", "pain"),
        ("wellbeing", None),
        ("symptom.other", None),
        ("vital.abc123.confirm", None),
    ],
)
def test_symptom_from_severity_node_id(node_id: str, expected: str | None) -> None:
    assert symptom_from_severity_node_id(node_id) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [(7, 7), (0, 0), (True, None), (False, None), ("7", None), (None, None), (3.5, None)],
)
def test_severity_from_normalised_value(value: object, expected: int | None) -> None:
    assert severity_from_normalised_value(value) == expected
