"""CV-10 end to end through DialogueGraphProcessor: the keypad language menu
alongside the spoken handshake, and the silence timeout. DB-backed (seeded
draft content, real ``call_turns`` rows), exercised through Pipecat's own
``run_test`` harness like test_dialogue.py.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Sequence

from pipecat.audio.dtmf.types import KeypadEntry
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    ErrorFrame,
    Frame,
    InputDTMFFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
    TTSUpdateSettingsFrame,
)
from pipecat.tests.utils import SleepFrame, run_test
from pipecat.transcriptions.language import Language
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from care_api.db.enums import CaptureState, LanguageCode
from care_api.db.models import CallAttempt, CallTurn, ContentItem, ContentVersion
from dialogue_engine.checkin import SymptomSpec
from dialogue_engine.language import SupportedLanguage
from voice_runner.dialogue import DialogueGraphProcessor
from voice_runner.extraction import HeuristicSlotExtractor

_START_TIMEOUT = 10.0
_SYMPTOMS = (
    SymptomSpec(symptom="pain", severity_prompt_key="symptom.pain.severity_0_10", ask_order=1),
)

_GREETING = "Hello, this is your care companion calling to check on you today."
_CONFIRM_EN = (
    "We have you down for English. If that's right, just say yes. If "
    "you'd prefer Marathi or Hindi instead, please say so now."
)
_MENU_HI = "हिंदी के लिए 1 दबाएं।"
_MENU_MR = "मराठीसाठी 2 दाबा."
_MENU_EN = "For English, press 3."
_WELLBEING_EN = "Good morning. How are you feeling today?"
_ACK_MR = "ठीक आहे, आता मराठीत बोलूया."
_ACK_HI = "ठीक है, अब हिंदी में बात करते हैं।"


class _RecordingSetLanguage:
    def __init__(self) -> None:
        self.calls: list[SupportedLanguage] = []

    async def __call__(self, language: SupportedLanguage) -> None:
        self.calls.append(language)


def _processor(
    db_session: Session,
    seeded_call: tuple[uuid.UUID, uuid.UUID],
    *,
    keypad_menu: bool = True,
    no_input_timeout_s: float = 30.0,
    set_language: _RecordingSetLanguage | None = None,
) -> DialogueGraphProcessor:
    call_id, patient_id = seeded_call
    return DialogueGraphProcessor(
        session=db_session,
        call_id=call_id,
        patient_id=patient_id,
        symptoms=_SYMPTOMS,
        initial_language=SupportedLanguage.ENGLISH,
        extractor=HeuristicSlotExtractor(),
        environment="development",
        allow_draft_content=True,
        set_language=set_language or _RecordingSetLanguage(),
        keypad_menu=keypad_menu,
        no_input_timeout_s=no_input_timeout_s,
    )


def _run(processor: DialogueGraphProcessor, frames: Sequence[Frame]) -> list[Frame]:
    async def scenario() -> list[Frame]:
        down, _up = await run_test(
            processor, frames_to_send=list(frames), start_timeout=_START_TIMEOUT
        )
        return list(down)

    return asyncio.run(scenario())


def _spoken(down: Sequence[Frame]) -> list[str]:
    return [f.text for f in down if isinstance(f, TTSSpeakFrame)]


def _speech_and_tts_language(down: Sequence[Frame]) -> list[str]:
    """Speech text and in-band TTS language changes, in the order TTS sees them."""
    out: list[str] = []
    for frame in down:
        if isinstance(frame, TTSSpeakFrame):
            out.append(frame.text)
        elif isinstance(frame, TTSUpdateSettingsFrame):
            assert frame.delta is not None
            out.append(f"<tts:{frame.delta.language}>")
    return out


def _handshake_turns(db_session: Session, call_id: uuid.UUID) -> list[CallTurn]:
    return list(
        db_session.execute(
            select(CallTurn)
            .where(CallTurn.call_id == call_id, CallTurn.slot == "language_handshake")
            .order_by(CallTurn.sequence)
        )
        .scalars()
        .all()
    )


def _answer_turns(db_session: Session, call_id: uuid.UUID) -> list[CallTurn]:
    """The handshake's outcome rows (a prompt row has no capture outcome slot... but
    carries prompt_content_id; an answer/no-input row never does)."""
    return [t for t in _handshake_turns(db_session, call_id) if t.prompt_content_id is None]


def _language_used(db_session: Session, call_id: uuid.UUID) -> LanguageCode | None:
    db_session.expire_all()
    call = db_session.get(CallAttempt, call_id)
    assert call is not None
    return call.language_used


def _dtmf(key: KeypadEntry) -> InputDTMFFrame:
    return InputDTMFFrame(button=key)


def test_cv10_the_menu_follows_the_handshake_prompt_each_line_in_its_own_language(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    down = _run(_processor(db_session, seeded_call), [])

    assert _speech_and_tts_language(down) == [
        _GREETING,
        _CONFIRM_EN,
        f"<tts:{Language.HI_IN}>",
        _MENU_HI,
        f"<tts:{Language.MR_IN}>",
        _MENU_MR,
        f"<tts:{Language.EN_IN}>",
        _MENU_EN,
        f"<tts:{Language.EN_IN}>",  # back to the call's own language
    ]
    call_id, _ = seeded_call
    menu_rows = db_session.execute(
        select(CallTurn).where(CallTurn.call_id == call_id, CallTurn.node_id == "language_menu")
    ).scalars()
    # Every menu line is a content-library reference, never a string literal.
    assert all(row.prompt_content_id is not None for row in menu_rows)


def test_cv10_no_menu_without_a_keypad(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    down = _run(_processor(db_session, seeded_call, keypad_menu=False), [])
    assert _spoken(down) == [_GREETING, _CONFIRM_EN]


def test_cv10_pressing_2_switches_to_marathi_and_starts_the_checkin_in_marathi(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    set_language = _RecordingSetLanguage()
    down = _run(
        _processor(db_session, seeded_call, set_language=set_language),
        [_dtmf(KeypadEntry.TWO)],
    )

    sequence = _speech_and_tts_language(down)
    after_menu = sequence[sequence.index(_MENU_EN) + 2 :]
    # TTS is switched in-band before the acknowledgement is queued.
    assert after_menu[:2] == [f"<tts:{Language.MR_IN}>", _ACK_MR]
    assert _WELLBEING_EN not in sequence  # the check-in went on in Marathi
    assert SupportedLanguage.MARATHI in set_language.calls  # STT retuned too

    call_id, _ = seeded_call
    answers = _answer_turns(db_session, call_id)
    assert [(t.raw_asr, t.capture) for t in answers] == [("dtmf:2", CaptureState.VALUE)]
    # Recent calls reads this column: it must say the language the call ended in,
    # not the preferred language the call was opened with (English here).
    assert _language_used(db_session, call_id) is LanguageCode.MARATHI


def test_cv10_pressing_the_key_for_the_language_on_file_just_confirms(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    down = _run(_processor(db_session, seeded_call), [_dtmf(KeypadEntry.THREE)])

    spoken = _spoken(down)
    assert spoken[spoken.index(_MENU_EN) + 1] == _WELLBEING_EN  # no acknowledgement
    call_id, _ = seeded_call
    assert [t.raw_asr for t in _answer_turns(db_session, call_id)] == ["dtmf:3"]
    assert _language_used(db_session, call_id) is LanguageCode.ENGLISH


def test_cv10_an_unmapped_key_reasks_the_handshake_and_menu(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    down = _run(_processor(db_session, seeded_call), [_dtmf(KeypadEntry.NINE)])

    assert _spoken(down) == [
        _GREETING,
        *[_CONFIRM_EN, _MENU_HI, _MENU_MR, _MENU_EN] * 2,
    ]
    call_id, _ = seeded_call
    answers = _answer_turns(db_session, call_id)
    assert [(t.raw_asr, t.capture, t.reask_count) for t in answers] == [
        ("dtmf:9", CaptureState.NOT_CAPTURED, 1)
    ]


def test_cv10_voice_still_works_alongside_the_keypad(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    down = _run(
        _processor(db_session, seeded_call),
        [TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None)],
    )

    spoken = _spoken(down)
    assert spoken[spoken.index(_MENU_EN) + 1] == _WELLBEING_EN
    call_id, _ = seeded_call
    assert [t.raw_asr for t in _answer_turns(db_session, call_id)] == ["yes"]


def test_cv10_a_spoken_switch_then_a_keypress(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    """Say "hindi" (acknowledged, handshake re-asked in Hindi), then press 2.
    The sleep matters: a keypress is a Pipecat system frame and would
    otherwise overtake the still-queued transcription."""
    down = _run(
        _processor(db_session, seeded_call),
        [
            TranscriptionFrame("hindi", "", "2026-01-01T00:00:00Z", None),
            SleepFrame(sleep=0.5),
            _dtmf(KeypadEntry.TWO),
        ],
    )

    spoken = _spoken(down)
    assert _ACK_HI in spoken
    assert spoken.index(_ACK_MR) > spoken.index(_ACK_HI)
    call_id, _ = seeded_call
    assert [t.raw_asr for t in _answer_turns(db_session, call_id)] == ["dtmf:2"]


def test_cv10_a_keypress_after_the_handshake_is_ignored(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    down = _run(
        _processor(db_session, seeded_call),
        [
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),
            SleepFrame(sleep=0.5),  # let the queued "yes" land before the system frame
            _dtmf(KeypadEntry.ONE),  # during the wellbeing question
        ],
    )

    spoken = _spoken(down)
    assert spoken[-1] == _WELLBEING_EN  # still waiting on wellbeing, in English
    assert _ACK_HI not in spoken
    call_id, _ = seeded_call
    assert [t.raw_asr for t in _answer_turns(db_session, call_id)] == ["yes"]


# --------------------------------------------------------------------------- #
# Silence
# --------------------------------------------------------------------------- #


def test_cv10_silence_reasks_then_continues_in_the_language_on_file(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    """max_reasks=2: two re-asks, then the third silence gives up — recorded
    not_captured, and the check-in starts in the on-file language."""
    silence = [BotStoppedSpeakingFrame(), SleepFrame(sleep=0.3)]
    down = _run(_processor(db_session, seeded_call, no_input_timeout_s=0.05), [*silence * 3])

    spoken = _spoken(down)
    assert spoken.count(_CONFIRM_EN) == 3
    assert spoken[-1] == _WELLBEING_EN
    call_id, _ = seeded_call
    answers = _answer_turns(db_session, call_id)
    assert [(t.raw_asr, t.capture, t.reask_count) for t in answers] == [
        (None, CaptureState.NOT_CAPTURED, 1),
        (None, CaptureState.NOT_CAPTURED, 2),
        (None, CaptureState.NOT_CAPTURED, 3),
    ]


def test_cv10_a_reply_cancels_the_silence_timer(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    down = _run(
        _processor(db_session, seeded_call, no_input_timeout_s=0.1),
        [
            BotStoppedSpeakingFrame(),
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),
            SleepFrame(sleep=0.3),
        ],
    )

    assert _spoken(down).count(_CONFIRM_EN) == 1
    call_id, _ = seeded_call
    assert [t.raw_asr for t in _answer_turns(db_session, call_id)] == ["yes"]


def test_cv10_the_bot_speaking_again_cancels_the_silence_timer(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    down = _run(
        _processor(db_session, seeded_call, no_input_timeout_s=0.1),
        [BotStoppedSpeakingFrame(), BotStartedSpeakingFrame(), SleepFrame(sleep=0.3)],
    )

    assert _spoken(down).count(_CONFIRM_EN) == 1
    call_id, _ = seeded_call
    assert _answer_turns(db_session, call_id) == []


def test_cv10_a_pending_silence_timer_is_cancelled_when_the_call_ends(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    down = _run(
        _processor(db_session, seeded_call, no_input_timeout_s=30.0),
        [BotStoppedSpeakingFrame(), BotStoppedSpeakingFrame()],  # second is a no-op
    )

    assert not any(isinstance(f, ErrorFrame) for f in down)
    call_id, _ = seeded_call
    assert _answer_turns(db_session, call_id) == []


def test_cv10_no_silence_timer_outside_the_handshake(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    down = _run(
        _processor(db_session, seeded_call, no_input_timeout_s=0.05),
        [
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),
            BotStoppedSpeakingFrame(),  # after the wellbeing question
            SleepFrame(sleep=0.3),
        ],
    )

    assert _spoken(down).count(_WELLBEING_EN) == 1  # not re-asked on silence


# --------------------------------------------------------------------------- #
# Missing content fails loudly, as everywhere else
# --------------------------------------------------------------------------- #


def _delete_content_versions(db_session: Session, key: str) -> None:
    item = db_session.execute(select(ContentItem).where(ContentItem.key == key)).scalar_one()
    db_session.execute(delete(ContentVersion).where(ContentVersion.content_id == item.id))
    db_session.commit()


def test_cv10_missing_menu_content_ends_the_call(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    _delete_content_versions(db_session, "language_menu.option")

    down = _run(_processor(db_session, seeded_call), [])

    assert any(isinstance(f, ErrorFrame) for f in down)
    assert _MENU_MR not in _spoken(down)


def test_cv10_missing_handshake_content_ends_the_call_before_the_menu(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    _delete_content_versions(db_session, "language_handshake.confirm")

    down = _run(_processor(db_session, seeded_call), [])

    assert any(isinstance(f, ErrorFrame) for f in down)
    assert _MENU_HI not in _spoken(down)


def test_cv10_missing_acknowledgement_after_a_keypress_ends_the_call(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    _delete_content_versions(db_session, "language_switch.acknowledged")

    down = _run(_processor(db_session, seeded_call), [_dtmf(KeypadEntry.ONE)])

    assert any(isinstance(f, ErrorFrame) for f in down)
    assert _WELLBEING_EN not in _spoken(down)
