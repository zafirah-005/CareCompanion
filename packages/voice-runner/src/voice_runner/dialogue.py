"""The real dialogue processor: dialogue-engine's flow graph + content-service's
approved content library, replacing the Phase 1.5 hardcoded
``ScriptedCheckInProcessor`` stub.

Two ``dialogue_engine`` graphs run one after another in the same call, exactly
as ``dialogue_engine.language_handshake`` documents ("composed before the rest
of a call's graph, not merged into it"): the language handshake first, then
the morning check-in, seeded with whatever language the handshake settled on.

Every prompt this processor speaks comes from ``content_service.resolution
.resolve_for_speech`` — never a Python string literal (CLAUDE.md) — and every
turn (a prompt spoken, or a patient's settled answer) is written via
``voice_runner.persistence`` as it happens, not buffered until hang-up.

A missing translation (no mr/hi content has been authored yet — see
content_service.seed's module docstrings) is not a bug to work around: it ends
the call loudly with an ``ErrorFrame`` rather than silently falling back to
another language or guessing what to say.

CV-10 keypad menu: an ``InputDTMFFrame`` during the handshake goes through
``dialogue_engine.engine.advance_language_key`` — alongside the spoken answer,
never instead of it. With ``keypad_menu`` on (the phone path; the local mic
has no keypad), each handshake prompt is followed by the menu lines, each in
its own language. Silence after the handshake prompt finishes playing is
re-asked after ``no_input_timeout_s``, then recorded ``not_captured``; the call
continues in the language on file.

Every language change is sent to TTS *in-band* (a ``TTSUpdateSettingsFrame``
queued behind the speech already pushed) so a line queued before the change is
still spoken in the old language — the menu depends on this.
"""

from __future__ import annotations

import asyncio
import datetime
import enum
import itertools
import sys
import uuid
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    EndFrame,
    ErrorFrame,
    Frame,
    InputDTMFFrame,
    StartFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
    TTSUpdateSettingsFrame,
    VADUserStartedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.settings import TTSSettings
from pipecat.transcriptions.language import Language
from sqlalchemy.orm import Session

from care_api.db.enums import CaptureState as DbCaptureState
from care_api.db.enums import ContentApprovalState, LanguageCode
from care_api.services.alerts import record_alert
from content_service.clinical_routing import handle_clinical_question
from content_service.resolution import (
    ContentNotFoundError,
    NoApprovedContentError,
    ResolvedContent,
    render_text,
    resolve_for_speech,
)
from dialogue_engine.checkin import (
    CheckInKind,
    SymptomSpec,
    build_evening_checkin,
    build_morning_checkin,
    observe_checkin,
)
from dialogue_engine.engine import (
    AdvanceResult,
    LanguageSwitch,
    advance,
    advance_language_key,
    advance_no_input,
)
from dialogue_engine.extraction import SlotExtractor
from dialogue_engine.language import SupportedLanguage
from dialogue_engine.language_handshake import (
    LANGUAGE_MENU,
    LANGUAGE_MENU_KEYS,
    LANGUAGE_MENU_OPTION_KEY,
    build_language_handshake,
)
from dialogue_engine.progress_summary import SummaryLine
from dialogue_engine.state import CaptureState as DialogueCaptureState
from dialogue_engine.state import DialogueState, SlotRecord, start
from voice_runner import persistence
from voice_runner.hot_rules import (
    HotCheckResult,
    check_hot_rules_on_symptom,
    severity_from_normalised_value,
    symptom_from_severity_node_id,
)

GREETING_CONTENT_KEY = "greeting.checkin_opening"
CLOSING_CONTENT_KEY = "checkin.closing"
#: 4.3: the one call a completed programme places — see CheckInKind.PROGRAMME_CLOSING.
PROGRAMME_CLOSING_CONTENT_KEY = "programme.closing"
LANGUAGE_SWITCH_ACK_KEY = "language_switch.acknowledged"

#: Called whenever the call's language changes (handshake result, or a
#: mid-call switch) so the caller can retune STT to match — see pipeline.py's
#: ``_retune_stt_language``. TTS is retuned in-band by this processor instead.
SetLanguage = Callable[[SupportedLanguage], Awaitable[None]]

#: Provider-neutral BCP-47 codes for an in-band TTS language change.
_TTS_LANGUAGE: dict[SupportedLanguage, Language] = {
    SupportedLanguage.MARATHI: Language.MR_IN,
    SupportedLanguage.HINDI: Language.HI_IN,
    SupportedLanguage.ENGLISH: Language.EN_IN,
}

#: How long after the handshake prompt finishes playing to wait for a key or
#: a reply before re-asking. Generous on purpose: elderly patients, and
#: architecture.md prefers a beat of silence over rushing them.
DEFAULT_NO_INPUT_TIMEOUT_S = 10.0


class _Phase(enum.Enum):
    NOT_STARTED = enum.auto()
    HANDSHAKE = enum.auto()
    CHECKIN = enum.auto()
    DONE = enum.auto()


class DialogueGraphProcessor(FrameProcessor):
    def __init__(
        self,
        *,
        session: Session,
        call_id: uuid.UUID,
        patient_id: uuid.UUID,
        symptoms: Sequence[SymptomSpec],
        initial_language: SupportedLanguage,
        extractor: SlotExtractor,
        environment: str,
        allow_draft_content: bool,
        set_language: SetLanguage,
        kind: CheckInKind = CheckInKind.MORNING,
        #: PR-01: the end-of-day voice summary — spoken after the check-in
        #: graph completes and before the closing script. Empty for a
        #: morning call, or an evening call with nothing to report.
        summary_lines: Sequence[SummaryLine] = (),
        #: CV-10: speak the keypad language menu after each handshake prompt.
        #: Only where there is a keypad (the phone path).
        keypad_menu: bool = False,
        no_input_timeout_s: float = DEFAULT_NO_INPUT_TIMEOUT_S,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._session = session
        self._call_id = call_id
        self._patient_id = patient_id
        self._symptoms = list(symptoms)
        self._extractor = extractor
        self._environment = environment
        self._allow_draft_content = allow_draft_content
        self._set_language = set_language
        self._kind = kind
        self._summary_lines = list(summary_lines)
        self._keypad_menu = keypad_menu
        self._no_input_timeout_s = no_input_timeout_s
        self._no_input_task: asyncio.Task[None] | None = None
        self._sequence_numbers = itertools.count(1)
        self._phase = _Phase.NOT_STARTED
        self._state: DialogueState = start(build_language_handshake(), language=initial_language)

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)

        if isinstance(frame, StartFrame):
            await self.push_frame(frame, direction)
            if self._phase is _Phase.NOT_STARTED:
                await self._start_call()
            return

        if isinstance(
            frame,
            TranscriptionFrame
            | InputDTMFFrame
            | VADUserStartedSpeakingFrame
            | BotStartedSpeakingFrame,
        ):
            # The patient is answering, or the bot is talking again — either
            # way this isn't silence.
            await self._cancel_no_input_timer()

        if isinstance(frame, TranscriptionFrame) and self._phase in (
            _Phase.HANDSHAKE,
            _Phase.CHECKIN,
        ):
            await self._handle_utterance(frame.text)
            return  # consumed — the raw transcript is not forwarded to TTS

        if isinstance(frame, InputDTMFFrame) and self._phase is _Phase.HANDSHAKE:
            await self._handle_language_key(frame.button.value)
            return  # consumed; keypresses outside the handshake pass through unused

        if isinstance(frame, BotStoppedSpeakingFrame) and self._phase is _Phase.HANDSHAKE:
            self._start_no_input_timer()

        await self.push_frame(frame, direction)

    async def cleanup(self) -> None:
        await self._cancel_no_input_timer()
        await super().cleanup()

    async def _start_call(self) -> None:
        resolved = await self._speak_content(GREETING_CONTENT_KEY, node_id="greeting")
        if resolved is None:
            return
        self._phase = _Phase.HANDSHAKE
        await self._ask_current_node()

    async def _handle_utterance(self, utterance: str) -> None:
        result: AdvanceResult = advance(self._state, utterance=utterance, extractor=self._extractor)
        self._state = result.state

        if result.clinical_question is not None:
            ok = await self._handle_clinical_question(result.clinical_question.question_verbatim)
            if ok:
                await self._ask_current_node()
            return

        if result.language_switch is not None:
            ok = await self._handle_language_switch(result.language_switch)
            if ok:
                await self._ask_current_node()
            return

        if result.record is not None:
            self._persist_record(result.record)
            if await self._check_hot_rules(result.record):
                return  # ES-03: emergency script already played, call already ending

        await self._continue_dialogue()

    async def _handle_language_key(self, key: str) -> None:
        """CV-10: a keypad press on the handshake. Never reaches the extractor."""
        result = advance_language_key(self._state, key=key, keymap=LANGUAGE_MENU_KEYS)
        self._state = result.state
        assert result.record is not None  # a keypress always settles or re-asks the node
        self._persist_record(result.record)
        if result.language_switch is not None:
            ok = await self._handle_language_switch(result.language_switch)
            if not ok:
                return
        await self._continue_dialogue()

    async def _handle_no_input(self) -> None:
        result = advance_no_input(self._state)
        self._state = result.state
        assert result.record is not None  # silence always re-asks or gives up
        self._persist_record(result.record)
        await self._continue_dialogue()

    async def _continue_dialogue(self) -> None:
        """After a settled or re-asked turn: the next prompt, or the next phase."""
        if self._state.current_node_id is not None:
            await self._ask_current_node()  # a re-ask, or the next node
            return
        await self._advance_phase()

    def _start_no_input_timer(self) -> None:
        if self._no_input_task is None:
            self._no_input_task = self.create_task(self._no_input_after_timeout())

    async def _cancel_no_input_timer(self) -> None:
        task, self._no_input_task = self._no_input_task, None
        if task is not None:
            await self.cancel_task(task)

    async def _no_input_after_timeout(self) -> None:
        await asyncio.sleep(self._no_input_timeout_s)
        # Only ever armed during the handshake, and every way out of it
        # (a reply, a key, _fail_call) cancels this first.
        self._no_input_task = None
        await self._handle_no_input()

    async def _change_language(self, language: SupportedLanguage) -> None:
        await self._set_language(language)  # STT, via the pipeline
        await self._push_tts_language(language)
        persistence.set_language_used(
            self._session, call_id=self._call_id, language=LanguageCode(language.value)
        )

    async def _push_tts_language(self, language: SupportedLanguage) -> None:
        await self.push_frame(
            TTSUpdateSettingsFrame(delta=TTSSettings(language=_TTS_LANGUAGE[language])),
            FrameDirection.DOWNSTREAM,
        )

    async def _advance_phase(self) -> None:
        if self._phase is _Phase.HANDSHAKE:
            confirmed_language = self._state.language
            await self._change_language(confirmed_language)

            if self._kind is CheckInKind.PROGRAMME_CLOSING:
                # 4.3: no check-in graph at all — the handshake settles the
                # language, then the call goes straight to the closing script.
                resolved = await self._speak_content(
                    PROGRAMME_CLOSING_CONTENT_KEY, node_id="programme_closing"
                )
                if resolved is None:
                    return  # _fail_call already ended the call
                self._phase = _Phase.DONE
                await self.push_frame(EndFrame(), FrameDirection.DOWNSTREAM)
                return

            build_checkin = (
                build_morning_checkin
                if self._kind is CheckInKind.MORNING
                else build_evening_checkin
            )
            checkin_graph = build_checkin(self._symptoms, ask_other_symptoms=False)
            self._state = start(checkin_graph, language=confirmed_language)
            self._phase = _Phase.CHECKIN
            await self._ask_current_node()
            return

        # PR-01: the end-of-day summary, one plain announcement per line, no
        # patient reply expected — same "speak and move on" shape as the
        # closing script right after it, never the interactive graph above.
        for line in self._summary_lines:
            resolved = await self._speak_content(
                line.content_key,
                node_id=f"progress_summary.{line.content_key}",
                variables=line.variables,
            )
            if resolved is None:
                return  # _fail_call already ended the call
        self._summary_lines = []

        resolved = await self._speak_content(CLOSING_CONTENT_KEY, node_id="closing")
        if resolved is None:
            return
        self._phase = _Phase.DONE
        await self.push_frame(EndFrame(), FrameDirection.DOWNSTREAM)

    async def _ask_current_node(self) -> None:
        assert self._state.current_node_id is not None
        node = self._state.graph.nodes[self._state.current_node_id]
        resolved = await self._speak_content(
            node.prompt_key,
            node_id=node.id,
            slot=node.slot,
            reask_count=self._state.current_reask_count,
        )
        if resolved is not None and self._keypad_menu and self._phase is _Phase.HANDSHAKE:
            await self._speak_language_menu()

    async def _speak_language_menu(self) -> None:
        """CV-10: "हिंदी के लिए 1 दबाएं। मराठीसाठी 2 दाबा. For English, press 3." —
        each line resolved and voiced in its own language, then TTS is put back
        in the call's language before anything else is said."""
        for key, language in LANGUAGE_MENU:
            await self._push_tts_language(language)
            resolved = await self._speak_content(
                LANGUAGE_MENU_OPTION_KEY,
                node_id="language_menu",
                variables={"digit": key},
                language=language,
            )
            if resolved is None:
                return  # _fail_call already ended the call
        await self._push_tts_language(self._state.language)

    async def _handle_clinical_question(self, question_verbatim: str) -> bool:
        """MD-07: the fixed, non-model refusal path — never answered here."""
        try:
            resolved = handle_clinical_question(
                self._session,
                question_verbatim=question_verbatim,
                language=LanguageCode(self._state.language.value),
                environment=self._environment,
                allow_draft_content=self._allow_draft_content,
                patient_id=self._patient_id,
                call_id=self._call_id,
            )
        except (ContentNotFoundError, NoApprovedContentError) as exc:
            await self._fail_call(
                f"clinical-question refusal unavailable in {self._state.language.value!r}: {exc}"
            )
            return False
        await self._speak_resolved(resolved, node_id="clinical_question")
        return True

    async def _handle_language_switch(self, switch: LanguageSwitch) -> bool:
        await self._change_language(switch.new)
        resolved = await self._speak_content(LANGUAGE_SWITCH_ACK_KEY, node_id="language_switch")
        return resolved is not None

    async def _check_hot_rules(self, record: SlotRecord) -> bool:
        """ES-03: returns True iff a hot rule fired and the call is already
        ending — the caller must not continue the dialogue in that case."""
        if record.capture is not DialogueCaptureState.VALUE:
            return False
        symptom = symptom_from_severity_node_id(record.node_id)
        if symptom is None:
            return False
        severity = severity_from_normalised_value(record.normalised_value)
        if severity is None:
            return False

        now = datetime.datetime.now(datetime.UTC)
        hit = check_hot_rules_on_symptom(
            self._session, patient_id=self._patient_id, symptom=symptom, severity=severity, now=now
        )
        if hit is None:
            return False
        await self._handle_hot_alert(hit)
        return True

    async def _handle_hot_alert(self, hit: HotCheckResult) -> None:
        key = hit.rule_version.emergency_content_key
        assert key is not None  # DB CHECK ck_rule_versions_hot_requires_emergency_content_key
        try:
            resolved = resolve_for_speech(
                self._session,
                key=key,
                language=LanguageCode(self._state.language.value),
                environment=self._environment,
                allow_draft_content=self._allow_draft_content,
            )
        except (ContentNotFoundError, NoApprovedContentError) as exc:
            await self._fail_call(
                f"emergency script unavailable for rule={hit.alert.rule_id!r} "
                f"key={key!r} language={self._state.language.value!r}: {exc}"
            )
            return

        # Play the emergency script first — the patient hears help right
        # away — then raise the alert, then end the call (architecture.md).
        await self._speak_resolved(resolved, node_id="emergency_script")
        record_alert(
            self._session,
            engine_alert=hit.alert,
            rule_version=hit.rule_version,
            triggered_by_call_id=self._call_id,
        )
        self._phase = _Phase.DONE
        await self.push_frame(EndFrame(), FrameDirection.DOWNSTREAM)

    def _persist_symptom_answer(self, record: SlotRecord) -> None:
        """CI-04: a settled symptom answer is saved the moment it is settled,
        as a ``symptom_reports`` row linked to this patient and call. The value
        and its three-state capture come from dialogue-engine's own reading of
        the state (``observe_checkin``), never from this processor."""
        if not record.terminal or self._phase is not _Phase.CHECKIN:
            return
        symptom = symptom_from_severity_node_id(record.node_id)
        if symptom is None:
            return
        previous = persistence.previous_symptom_severity(
            self._session,
            patient_id=self._patient_id,
            symptom=symptom,
            before_call_id=self._call_id,
        )
        observations = observe_checkin(
            self._state,
            kind=self._kind,
            symptoms=self._symptoms,
            previous_severity={symptom: previous},
        )
        for observation in observations.symptoms:
            if observation.symptom == symptom and observation.is_configured:
                persistence.record_symptom_report(
                    self._session,
                    patient_id=self._patient_id,
                    call_id=self._call_id,
                    observation=observation,
                )
                # The rules engine decides whether this answer needs an alert.
                persistence.raise_call_alerts(
                    self._session, patient_id=self._patient_id, call_id=self._call_id
                )

    def _persist_record(self, record: SlotRecord) -> None:
        persistence.record_turn(
            self._session,
            call_id=self._call_id,
            sequence=next(self._sequence_numbers),
            node_id=record.node_id,
            slot=record.slot,
            raw_asr=record.raw_utterance,
            normalised_value=record.normalised_value,
            capture=DbCaptureState(record.capture.value),
            reask_count=record.reask_count,
        )
        self._persist_symptom_answer(record)

    async def _speak_content(
        self,
        key: str,
        *,
        node_id: str,
        slot: str | None = None,
        reask_count: int = 0,
        variables: dict[str, str] | None = None,
        #: Only the keypad menu overrides this: each of its lines is in its
        #: own language regardless of the call's.
        language: SupportedLanguage | None = None,
    ) -> ResolvedContent | None:
        language = language or self._state.language
        try:
            resolved = resolve_for_speech(
                self._session,
                key=key,
                language=LanguageCode(language.value),
                environment=self._environment,
                allow_draft_content=self._allow_draft_content,
            )
        except (ContentNotFoundError, NoApprovedContentError) as exc:
            await self._fail_call(f"no content for key={key!r} language={language.value!r}: {exc}")
            return None
        await self._speak_resolved(
            resolved, node_id=node_id, slot=slot, reask_count=reask_count, variables=variables
        )
        return resolved

    async def _speak_resolved(
        self,
        resolved: ResolvedContent,
        *,
        node_id: str,
        slot: str | None = None,
        reask_count: int = 0,
        variables: dict[str, str] | None = None,
    ) -> None:
        if resolved.approval_state != ContentApprovalState.APPROVED:
            print(
                f"[DRAFT CONTENT SPOKEN] key={resolved.key!r} version={resolved.version} "
                f"language={resolved.language.value!r} — not clinician-approved",
                file=sys.stderr,
            )
        text = render_text(resolved, variables)
        persistence.record_turn(
            self._session,
            call_id=self._call_id,
            sequence=next(self._sequence_numbers),
            node_id=node_id,
            slot=slot,
            capture=DbCaptureState.NOT_CAPTURED,
            reask_count=reask_count,
            prompt_content_id=resolved.content_version_id,
            prompt_content_version=resolved.version,
        )
        await self.push_frame(TTSSpeakFrame(text), FrameDirection.DOWNSTREAM)

    async def _fail_call(self, message: str) -> None:
        print(f"[voice-runner] ending call — {message}", file=sys.stderr)
        self._phase = _Phase.DONE
        await self._cancel_no_input_timer()
        await self.push_frame(ErrorFrame(message), FrameDirection.DOWNSTREAM)
        await self.push_frame(EndFrame(), FrameDirection.DOWNSTREAM)
