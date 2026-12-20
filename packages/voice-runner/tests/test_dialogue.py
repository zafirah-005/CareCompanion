"""DB-backed: DialogueGraphProcessor resolves every prompt from content-service
(seeded draft content — real approved content doesn't exist yet, see
content_service.seed's module docstrings) and persists every turn as it
happens. Exercised through Pipecat's own ``run_test`` harness, same pattern as
the Phase 1.5 stub's tests.
"""

from __future__ import annotations

import asyncio
import datetime
import uuid
from collections.abc import Sequence

import pytest
from pipecat.frames.frames import ErrorFrame, Frame, StartFrame, TranscriptionFrame, TTSSpeakFrame
from pipecat.tests.utils import run_test
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from care_api.db.enums import CaptureState, LanguageCode, SymptomTrend
from care_api.db.models import (
    AuditLog,
    CallAttempt,
    CallTurn,
    ContentGap,
    ContentItem,
    ContentVersion,
    SymptomReport,
)
from content_service.items import get_content_item_by_key
from content_service.versions import create_draft_version, publish_content_version
from dialogue_engine.checkin import CheckInKind, SymptomSpec
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.progress_summary import SummaryLine
from voice_runner.dialogue import DialogueGraphProcessor
from voice_runner.extraction import HeuristicSlotExtractor
from voice_runner.persistence import open_call_attempt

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
    db_session: Session,
    call_id: uuid.UUID,
    patient_id: uuid.UUID,
    *,
    kind: CheckInKind = CheckInKind.MORNING,
    summary_lines: tuple[SummaryLine, ...] = (),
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
        kind=kind,
        summary_lines=summary_lines,
    )


def _delete_content_versions(db_session: Session, key: str) -> None:
    """Simulates a content-library gap: the item exists but has no version at
    all, so resolve_for_speech raises loudly instead of guessing."""
    item = db_session.execute(select(ContentItem).where(ContentItem.key == key)).scalar_one()
    db_session.execute(delete(ContentVersion).where(ContentVersion.content_id == item.id))
    db_session.commit()


class _FakeTTSProvider:
    name = "fake"

    def synthesize(self, text: str, *, language: str, voice: str):
        from providers.tts.base import SynthesisResult

        return SynthesisResult(audio=b"fake audio", latency_ms=1.0)


class _FakeAudioStore:
    def save(self, content: bytes, *, key: str) -> str:
        return f"fake://{key}"


def _approve_content(
    db_session: Session, key: str, *, language: LanguageCode = LanguageCode.ENGLISH
) -> None:
    item = db_session.execute(select(ContentItem).where(ContentItem.key == key)).scalar_one()
    version = db_session.execute(
        select(ContentVersion).where(
            ContentVersion.content_id == item.id, ContentVersion.language == language
        )
    ).scalar_one()
    publish_content_version(
        db_session,
        version,
        approved_by="Dr. Test Clinician",
        tts_provider=_FakeTTSProvider(),
        audio_store=_FakeAudioStore(),
    )


def _run(processor: DialogueGraphProcessor, frames_to_send: Sequence[Frame]) -> list[Frame]:
    async def scenario() -> list[Frame]:
        down, _up = await run_test(
            processor, frames_to_send=list(frames_to_send), start_timeout=_START_TIMEOUT
        )
        return list(down)

    return asyncio.run(scenario())


def test_full_checkin_speaks_seeded_content_in_order_and_completes(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    call_id, patient_id = seeded_call
    processor = _build_processor(db_session, call_id, patient_id)

    down = _run(
        processor,
        frames_to_send=[
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),  # language handshake
            TranscriptionFrame("I am okay", "", "2026-01-01T00:00:01Z", None),  # wellbeing
            TranscriptionFrame("seven", "", "2026-01-01T00:00:02Z", None),  # pain severity
            TranscriptionFrame("2", "", "2026-01-01T00:00:03Z", None),  # breathlessness severity
        ],
    )

    tts_texts = [f.text for f in down if isinstance(f, TTSSpeakFrame)]
    assert tts_texts == [
        "Hello, this is your care companion calling to check on you today.",
        "We have you down for English. If that's right, just say yes. If "
        "you'd prefer Marathi or Hindi instead, please say so now.",
        "Good morning. How are you feeling today?",
        "On a scale of 0 to 10, where 0 means no pain and 10 means the "
        "worst pain you can imagine, how much pain are you in right now?",
        "On a scale of 0 to 10, where 0 means no difficulty breathing and "
        "10 means the worst breathing difficulty you can imagine, how "
        "would you rate your breathing right now?",
        "Thank you for talking with me today. Take care, and we will call again soon.",
    ]

    turns = (
        db_session.execute(
            select(CallTurn).where(CallTurn.call_id == call_id).order_by(CallTurn.sequence)
        )
        .scalars()
        .all()
    )
    answer_turns = [t for t in turns if t.raw_asr is not None]
    assert [(t.node_id, t.raw_asr, t.capture) for t in answer_turns] == [
        ("language_handshake", "yes", CaptureState.VALUE),
        ("wellbeing", "I am okay", CaptureState.VALUE),
        ("symptom.pain.severity", "seven", CaptureState.VALUE),
        ("symptom.breathlessness.severity", "2", CaptureState.VALUE),
    ]
    # Every prompt turn carries a real content-library reference (CLAUDE.md:
    # patient-facing text never a Python string literal).
    prompt_turns = [t for t in turns if t.raw_asr is None]
    assert all(
        t.prompt_content_id is not None and t.prompt_content_version is not None
        for t in prompt_turns
    )


def test_evening_call_speaks_the_end_of_day_summary_before_closing(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    call_id, patient_id = seeded_call
    processor = _build_processor(
        db_session,
        call_id,
        patient_id,
        kind=CheckInKind.EVENING,
        summary_lines=(
            SummaryLine("progress.summary.medication", {"taken": "1", "scheduled": "2"}),
            SummaryLine("progress.summary.hydration", {"completed": "2", "scheduled": "3"}),
        ),
    )

    down = _run(
        processor,
        frames_to_send=[
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),  # language handshake
            TranscriptionFrame("I am okay", "", "2026-01-01T00:00:01Z", None),  # wellbeing
            TranscriptionFrame("seven", "", "2026-01-01T00:00:02Z", None),  # pain severity
            TranscriptionFrame("2", "", "2026-01-01T00:00:03Z", None),  # breathlessness severity
        ],
    )

    tts_texts = [f.text for f in down if isinstance(f, TTSSpeakFrame)]
    assert tts_texts[2] == "Good evening. How have you been feeling this evening?"
    assert tts_texts[-3:] == [
        "Today you took 1 of 2 medicines.",
        "You completed 2 of 3 hydration reminders today.",
        "Thank you for talking with me today. Take care, and we will call again soon.",
    ]


def test_morning_call_has_no_summary_lines_by_default(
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
            TranscriptionFrame("2", "", "2026-01-01T00:00:03Z", None),
        ],
    )

    tts_texts = [f.text for f in down if isinstance(f, TTSSpeakFrame)]
    assert tts_texts[-1] == (
        "Thank you for talking with me today. Take care, and we will call again soon."
    )
    assert "medicines" not in tts_texts[-1]


def test_programme_closing_call_skips_the_checkin_graph_entirely(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    """4.3: a completed programme's one remaining call speaks the closing
    script right after the language handshake — no wellbeing question, no
    symptom severity questions, nothing that expects an answer."""
    call_id, patient_id = seeded_call
    processor = _build_processor(
        db_session, call_id, patient_id, kind=CheckInKind.PROGRAMME_CLOSING
    )

    down = _run(
        processor,
        frames_to_send=[
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),  # language handshake
        ],
    )

    tts_texts = [f.text for f in down if isinstance(f, TTSSpeakFrame)]
    assert tts_texts == [
        "Hello, this is your care companion calling to check on you today.",
        "We have you down for English. If that's right, just say yes. If "
        "you'd prefer Marathi or Hindi instead, please say so now.",
        "Your care programme with us is now complete. We will not be calling you "
        "for daily check-ins anymore. Thank you for talking with us, and take care.",
    ]
    turns = (
        db_session.execute(
            select(CallTurn).where(CallTurn.call_id == call_id).order_by(CallTurn.sequence)
        )
        .scalars()
        .all()
    )
    prompt_turns = [t for t in turns if t.raw_asr is None]
    assert [t.node_id for t in prompt_turns] == [
        "greeting",
        "language_handshake",
        "programme_closing",
    ]
    answer_turns = [t for t in turns if t.raw_asr is not None]
    assert [(t.node_id, t.raw_asr) for t in answer_turns] == [("language_handshake", "yes")]


@pytest.mark.parametrize(
    ("language", "expected_texts"),
    [
        (
            SupportedLanguage.MARATHI,
            [
                "नमस्कार, मी तुमची केअर कंपॅनियन आहे, आज तुमची विचारपूस करण्यासाठी कॉल करत आहे.",
                'आमच्याकडे तुमची भाषा मराठी नोंदवली आहे. हे बरोबर असेल तर "हो" म्हणा. '
                "जर तुम्हाला इंग्रजी किंवा हिंदी भाषा हवी असेल, तर आत्ता तसं सांगा.",
                "सुप्रभात. आज तुम्हाला कसं वाटतंय?",
                "0 ते 10 च्या प्रमाणात, जिथे 0 म्हणजे वेदना नाही आणि 10 म्हणजे तुम्ही कल्पना "
                "करू शकता ती सर्वात तीव्र वेदना, आत्ता तुम्हाला किती वेदना होत आहेत?",
                "0 ते 10 च्या प्रमाणात, जिथे 0 म्हणजे श्वास घेण्यास अजिबात त्रास नाही आणि 10 "
                "म्हणजे तुम्ही कल्पना करू शकता तो सर्वात तीव्र त्रास, आत्ता तुम्ही तुमच्या "
                "श्वासाला किती गुण द्याल?",
                "आज माझ्याशी बोलल्याबद्दल धन्यवाद. काळजी घ्या, आम्ही लवकरच पुन्हा कॉल करू.",
            ],
        ),
        (
            SupportedLanguage.HINDI,
            [
                "नमस्ते, मैं आपकी केयर कंपैनियन बोल रही हूं, आज आपका हाल जानने के लिए कॉल कर रही हूं।",
                'हमारे पास आपकी भाषा हिंदी दर्ज है। अगर यह सही है, तो "हां" कहें। '
                "अगर आप इसके बजाय अंग्रेज़ी या मराठी में बात करना चाहते हैं, तो अभी बताएं।",
                "सुप्रभात। आज आप कैसा महसूस कर रहे हैं?",
                "0 से 10 के पैमाने पर, जहां 0 का मतलब है कोई दर्द नहीं और 10 का मतलब है "
                "सबसे तेज़ दर्द जिसकी आप कल्पना कर सकते हैं, अभी आपको कितना दर्द हो रहा है?",
                "0 से 10 के पैमाने पर, जहां 0 का मतलब है सांस लेने में कोई दिक्कत नहीं और 10 "
                "का मतलब है सबसे ज़्यादा सांस लेने में तकलीफ़ जिसकी आप कल्पना कर सकते हैं, "
                "अभी आप अपनी सांस को कितना अंक देंगे?",
                "आज मुझसे बात करने के लिए धन्यवाद। अपना ख्याल रखें, हम जल्द ही फिर से कॉल करेंगे।",
            ],
        ),
    ],
)
def test_full_checkin_completes_in_mr_and_hi_without_no_approved_content_error(
    db_session: Session,
    seeded_call: tuple[uuid.UUID, uuid.UUID],
    language: SupportedLanguage,
    expected_texts: list[str],
) -> None:
    """2026-09-09: mr/hi are now seeded (machine-translated draft) for every
    key this call touches, so the whole call must complete exactly like the
    English case — no ErrorFrame, no NoApprovedContentError — even though the
    yes/no and number answers below stay English (dialogue_engine.validators
    .yes_no and the number parse are not language-localised; that is a
    pre-existing, separate gap, not something this test covers)."""
    call_id, patient_id = seeded_call
    processor = DialogueGraphProcessor(
        session=db_session,
        call_id=call_id,
        patient_id=patient_id,
        symptoms=_SYMPTOMS,
        initial_language=language,
        extractor=HeuristicSlotExtractor(),
        environment="development",
        allow_draft_content=True,
        set_language=_noop_set_language,
    )

    down = _run(
        processor,
        frames_to_send=[
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),
            TranscriptionFrame("I am okay", "", "2026-01-01T00:00:01Z", None),
            TranscriptionFrame("seven", "", "2026-01-01T00:00:02Z", None),
            TranscriptionFrame("2", "", "2026-01-01T00:00:03Z", None),
        ],
    )

    assert [f for f in down if isinstance(f, ErrorFrame)] == []
    tts_texts = [f.text for f in down if isinstance(f, TTSSpeakFrame)]
    assert tts_texts == expected_texts


def test_an_unrecognised_severity_answer_is_reasked_then_captured(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    call_id, patient_id = seeded_call
    processor = _build_processor(db_session, call_id, patient_id)

    down = _run(
        processor,
        frames_to_send=[
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),
            TranscriptionFrame("I am okay", "", "2026-01-01T00:00:01Z", None),
            TranscriptionFrame("banana", "", "2026-01-01T00:00:02Z", None),  # not a number
            TranscriptionFrame("seven", "", "2026-01-01T00:00:03Z", None),
        ],
    )

    tts_texts = [f.text for f in down if isinstance(f, TTSSpeakFrame)]
    pain_prompt = (
        "On a scale of 0 to 10, where 0 means no pain and 10 means the "
        "worst pain you can imagine, how much pain are you in right now?"
    )
    assert tts_texts.count(pain_prompt) == 2  # asked, then re-asked after the unrecognised answer

    turns = (
        db_session.execute(
            select(CallTurn).where(CallTurn.call_id == call_id).order_by(CallTurn.sequence)
        )
        .scalars()
        .all()
    )
    pain_answers = [
        t for t in turns if t.node_id == "symptom.pain.severity" and t.raw_asr is not None
    ]
    # "seven"'s reask_count is 1, not 0 — it settles the re-ask attempt that
    # "banana" opened, per dialogue_engine.engine.advance's own accounting.
    assert [(t.raw_asr, t.capture, t.reask_count) for t in pain_answers] == [
        ("banana", CaptureState.NOT_CAPTURED, 1),
        ("seven", CaptureState.VALUE, 1),
    ]


def test_a_clinical_question_gets_the_fixed_refusal_and_reasks_the_same_node(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    call_id, patient_id = seeded_call
    processor = _build_processor(db_session, call_id, patient_id)

    down = _run(
        processor,
        frames_to_send=[
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),
            TranscriptionFrame(
                "what dosage should i take", "", "2026-01-01T00:00:01Z", None
            ),  # MD-07
            TranscriptionFrame("I am okay", "", "2026-01-01T00:00:02Z", None),
        ],
    )

    tts_texts = [f.text for f in down if isinstance(f, TTSSpeakFrame)]
    assert (
        "That's a question for your doctor or care team, not something I'm "
        "able to answer. I'll make sure they know you asked." in tts_texts
    )
    # MD-07's own contract (dialogue_engine.engine._raise_clinical_question):
    # nothing about dialogue progress changes, so the wellbeing node — the one
    # being asked when the clinical question came in — is re-presented after
    # the refusal: once before the question, once as the re-ask.
    assert tts_texts.count("Good morning. How are you feeling today?") == 2

    gap = db_session.execute(select(ContentGap).where(ContentGap.call_id == call_id)).scalar_one()
    assert gap.question_verbatim == "what dosage should i take"
    assert gap.routed_to == "clinician"


def test_switching_language_mid_call_now_completes(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    """2026-09-09: content_service.seed now ships machine-translated draft
    mr/hi content too (see its modules' docstrings), so a mid-call switch away
    from English can complete end-to-end — CLAUDE.md's "never silently fall
    back or guess" is satisfied by the switch resolving real (draft) Hindi
    content, not by refusing to switch at all."""
    call_id, patient_id = seeded_call
    processor = _build_processor(db_session, call_id, patient_id)

    down = _run(
        processor,
        frames_to_send=[TranscriptionFrame("hindi", "", "2026-01-01T00:00:00Z", None)],
    )

    assert [f for f in down if isinstance(f, ErrorFrame)] == []
    tts_texts = [f.text for f in down if isinstance(f, TTSSpeakFrame)]
    assert tts_texts == [
        "Hello, this is your care companion calling to check on you today.",
        "We have you down for English. If that's right, just say yes. If "
        "you'd prefer Marathi or Hindi instead, please say so now.",
        "ठीक है, अब हिंदी में बात करते हैं।",
        'हमारे पास आपकी भाषा हिंदी दर्ज है। अगर यह सही है, तो "हां" कहें। '
        "अगर आप इसके बजाय अंग्रेज़ी या मराठी में बात करना चाहते हैं, तो अभी बताएं।",
    ]


def test_draft_content_is_flagged_when_spoken(
    db_session: Session,
    seeded_call: tuple[uuid.UUID, uuid.UUID],
    capsys: pytest.CaptureFixture[str],
) -> None:
    call_id, patient_id = seeded_call
    processor = _build_processor(db_session, call_id, patient_id)

    _run(processor, frames_to_send=[])

    captured = capsys.readouterr()
    assert "DRAFT CONTENT SPOKEN" in captured.err
    assert "greeting.checkin_opening" in captured.err


def test_approved_content_is_not_flagged_as_draft(
    db_session: Session,
    seeded_call: tuple[uuid.UUID, uuid.UUID],
    capsys: pytest.CaptureFixture[str],
) -> None:
    call_id, patient_id = seeded_call
    _approve_content(db_session, "greeting.checkin_opening")
    processor = _build_processor(db_session, call_id, patient_id)

    _run(processor, frames_to_send=[])

    captured = capsys.readouterr()
    assert "greeting.checkin_opening" not in captured.err


def test_a_second_start_frame_does_not_repeat_the_greeting(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    """A duplicate StartFrame (e.g. a transport reconnect) must not re-trigger
    the greeting/handshake — the phase guard exists for exactly this."""
    call_id, patient_id = seeded_call
    processor = _build_processor(db_session, call_id, patient_id)

    # The harness's own pipeline startup already delivers one real StartFrame
    # before frames_to_send is pushed, so this is a genuine *second* one.
    down = _run(processor, frames_to_send=[StartFrame()])

    tts_texts = [f.text for f in down if isinstance(f, TTSSpeakFrame)]
    assert tts_texts == [
        "Hello, this is your care companion calling to check on you today.",
        "We have you down for English. If that's right, just say yes. If "
        "you'd prefer Marathi or Hindi instead, please say so now.",
    ]


def test_missing_greeting_content_ends_the_call_immediately(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    call_id, patient_id = seeded_call
    _delete_content_versions(db_session, "greeting.checkin_opening")
    processor = _build_processor(db_session, call_id, patient_id)

    down = _run(processor, frames_to_send=[])

    assert any(isinstance(f, ErrorFrame) for f in down)
    assert not any(isinstance(f, TTSSpeakFrame) for f in down)


def test_missing_closing_content_ends_the_call_at_the_last_step(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    call_id, patient_id = seeded_call
    _delete_content_versions(db_session, "checkin.closing")
    processor = _build_processor(db_session, call_id, patient_id)

    down = _run(
        processor,
        frames_to_send=[
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),
            TranscriptionFrame("I am okay", "", "2026-01-01T00:00:01Z", None),
            TranscriptionFrame("seven", "", "2026-01-01T00:00:02Z", None),
            TranscriptionFrame("2", "", "2026-01-01T00:00:03Z", None),
        ],
    )

    assert any(isinstance(f, ErrorFrame) for f in down)


def test_missing_programme_closing_content_ends_the_call(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    """4.3: the same loud-failure posture as every other content lookup —
    never a silent fallback, even on the one call a completed programme
    still places."""
    call_id, patient_id = seeded_call
    _delete_content_versions(db_session, "programme.closing")
    processor = _build_processor(
        db_session, call_id, patient_id, kind=CheckInKind.PROGRAMME_CLOSING
    )

    down = _run(
        processor,
        frames_to_send=[
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),  # language handshake
        ],
    )

    assert any(isinstance(f, ErrorFrame) for f in down)


def test_missing_clinical_refusal_content_ends_the_call(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    call_id, patient_id = seeded_call
    _delete_content_versions(db_session, "refusal.clinical_question")
    processor = _build_processor(db_session, call_id, patient_id)

    down = _run(
        processor,
        frames_to_send=[
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),
            TranscriptionFrame("what dosage should i take", "", "2026-01-01T00:00:01Z", None),
        ],
    )

    assert any(isinstance(f, ErrorFrame) for f in down)


def test_a_successful_language_switch_reasks_the_same_node_in_the_new_language(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    """CV-11 end to end: a switch that *does* have content on the other side
    completes, unlike the fail-loud case above. Real approved Hindi content
    doesn't exist yet (see content_service.seed's docstrings) — this test adds
    its own throwaway Hindi draft rows purely to exercise the code path, not
    as demo/library content."""
    call_id, patient_id = seeded_call
    for key, hindi_body in (
        ("language_handshake.confirm", "hindi placeholder for testing only"),
        ("language_switch.acknowledged", "hindi acknowledgement placeholder for testing only"),
    ):
        item = get_content_item_by_key(db_session, key)
        assert item is not None
        create_draft_version(
            db_session, content_id=item.id, language=LanguageCode.HINDI, body=hindi_body
        )
    db_session.commit()
    processor = _build_processor(db_session, call_id, patient_id)

    down = _run(
        processor,
        frames_to_send=[TranscriptionFrame("hindi", "", "2026-01-01T00:00:00Z", None)],
    )

    tts_texts = [f.text for f in down if isinstance(f, TTSSpeakFrame)]
    assert tts_texts == [
        "Hello, this is your care companion calling to check on you today.",
        "We have you down for English. If that's right, just say yes. If "
        "you'd prefer Marathi or Hindi instead, please say so now.",
        "hindi acknowledgement placeholder for testing only",
        "hindi placeholder for testing only",  # the handshake node, re-asked in Hindi
    ]
    assert not any(isinstance(f, ErrorFrame) for f in down)


def _symptom_reports(db_session: Session, call_id: uuid.UUID) -> list[SymptomReport]:
    return list(
        db_session.execute(
            select(SymptomReport)
            .where(SymptomReport.call_id == call_id)
            .order_by(SymptomReport.created_at)
        )
        .scalars()
        .all()
    )


def test_each_symptom_answer_is_saved_linked_to_the_patient_and_the_call(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    """CI-04: a settled severity answer becomes a symptom_reports row when it
    is said, not at hang-up."""
    call_id, patient_id = seeded_call
    processor = _build_processor(db_session, call_id, patient_id)

    # Stop after the pain answer: breathlessness is asked but never answered.
    _run(
        processor,
        frames_to_send=[
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),
            TranscriptionFrame("I am okay", "", "2026-01-01T00:00:01Z", None),
            TranscriptionFrame("seven", "", "2026-01-01T00:00:02Z", None),
        ],
    )

    reports = _symptom_reports(db_session, call_id)
    assert [(r.symptom, r.capture, r.severity, r.patient_id) for r in reports] == [
        ("pain", CaptureState.VALUE, 7, patient_id)
    ]
    assert reports[0].is_configured is True
    assert reports[0].trend is SymptomTrend.UNKNOWN  # no earlier reading to compare with
    audit_rows = (
        db_session.execute(
            select(AuditLog).where(
                AuditLog.event_type == "symptom_report.recorded", AuditLog.patient_id == patient_id
            )
        )
        .scalars()
        .all()
    )
    assert [row.subject_id for row in audit_rows] == [reports[0].id]


def test_a_full_checkin_saves_both_answers(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    call_id, patient_id = seeded_call
    processor = _build_processor(db_session, call_id, patient_id)

    _run(
        processor,
        frames_to_send=[
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),
            TranscriptionFrame("I am okay", "", "2026-01-01T00:00:01Z", None),
            TranscriptionFrame("seven", "", "2026-01-01T00:00:02Z", None),
            TranscriptionFrame("2", "", "2026-01-01T00:00:03Z", None),
        ],
    )

    reports = _symptom_reports(db_session, call_id)
    assert [(r.symptom, r.severity) for r in reports] == [("pain", 7), ("breathlessness", 2)]


def test_an_answer_that_never_became_a_number_is_saved_as_not_captured(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    """CLAUDE.md: never guess a value the patient did not clearly give."""
    call_id, patient_id = seeded_call
    processor = _build_processor(db_session, call_id, patient_id)

    _run(
        processor,
        frames_to_send=[
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),
            TranscriptionFrame("I am okay", "", "2026-01-01T00:00:01Z", None),
            TranscriptionFrame("banana", "", "2026-01-01T00:00:02Z", None),
            TranscriptionFrame("banana", "", "2026-01-01T00:00:03Z", None),
            TranscriptionFrame("banana", "", "2026-01-01T00:00:04Z", None),
        ],
    )

    reports = _symptom_reports(db_session, call_id)
    assert [(r.symptom, r.capture, r.severity) for r in reports] == [
        ("pain", CaptureState.NOT_CAPTURED, None)
    ]


def test_the_trend_compares_with_the_last_value_from_an_earlier_call(
    db_session: Session, seeded_call: tuple[uuid.UUID, uuid.UUID]
) -> None:
    call_id, patient_id = seeded_call
    this_call = db_session.get(CallAttempt, call_id)
    assert this_call is not None
    previous_call = open_call_attempt(
        db_session,
        patient_id=patient_id,
        programme_id=this_call.programme_id,
        language=LanguageCode.ENGLISH,
    )
    db_session.add(
        SymptomReport(
            patient_id=patient_id,
            symptom="pain",
            is_configured=True,
            capture=CaptureState.VALUE,
            severity=3,
            reported_on=datetime.date(2026, 1, 1),
            call_id=previous_call.id,
        )
    )
    db_session.commit()
    processor = _build_processor(db_session, call_id, patient_id)

    _run(
        processor,
        frames_to_send=[
            TranscriptionFrame("yes", "", "2026-01-01T00:00:00Z", None),
            TranscriptionFrame("I am okay", "", "2026-01-01T00:00:01Z", None),
            TranscriptionFrame("seven", "", "2026-01-01T00:00:02Z", None),
        ],
    )

    [report] = _symptom_reports(db_session, call_id)
    assert report.trend is SymptomTrend.WORSENED  # 3 -> 7; low is better
