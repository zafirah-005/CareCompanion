from __future__ import annotations

import uuid
from collections.abc import Sequence

import pytest
from sqlalchemy.orm import Session

from care_api.db.enums import ContentApprovalState, LanguageCode
from care_api.db.models import ContentItem
from content_service.config import DraftContentNotAllowedError
from content_service.resolution import (
    ContentNotFoundError,
    NoApprovedContentError,
    ResolvedContent,
    UndeclaredVariableError,
    render_text,
    resolve_for_speech,
)
from content_service.seed.clinical_placeholders import ITEMS as CLINICAL_ITEMS
from content_service.seed.run import seed_all
from content_service.versions import create_draft_version, publish_content_version
from providers.tts.base import SynthesisResult


def _resolved_content(*, body: str, variables: Sequence[str]) -> ResolvedContent:
    """A ResolvedContent for render_text tests — no DB needed, it's a plain
    dataclass produced by resolve_for_speech elsewhere."""
    return ResolvedContent(
        content_version_id=uuid.uuid4(),
        key="test.key",
        version=1,
        language=LanguageCode.ENGLISH,
        body=body,
        variables=tuple(variables),
        approval_state=ContentApprovalState.APPROVED,
    )


class _FakeTTSProvider:
    name = "fake"

    def synthesize(self, text: str, *, language: str, voice: str) -> SynthesisResult:
        return SynthesisResult(audio=b"x", latency_ms=1.0)


class _FakeAudioStore:
    def save(self, content: bytes, *, key: str) -> str:
        return f"fake://{key}"


@pytest.fixture
def approved_greeting_id(db_session: Session, migrated_db: str) -> uuid.UUID:
    del migrated_db
    item = ContentItem(key="greeting.checkin_opening", kind="script")
    db_session.add(item)
    db_session.flush()
    version = create_draft_version(
        db_session, content_id=item.id, language=LanguageCode.ENGLISH, body="Hello."
    )
    publish_content_version(
        db_session,
        version,
        approved_by="Dr. Test",
        tts_provider=_FakeTTSProvider(),
        audio_store=_FakeAudioStore(),
    )
    return item.id


def test_resolves_an_approved_version(db_session: Session, approved_greeting_id: uuid.UUID) -> None:
    del approved_greeting_id
    resolved = resolve_for_speech(
        db_session,
        key="greeting.checkin_opening",
        language=LanguageCode.ENGLISH,
        environment="production",
        allow_draft_content=False,
    )

    assert resolved.body == "Hello."
    assert resolved.key == "greeting.checkin_opening"
    assert resolved.version == 1


def test_unknown_key_raises_content_not_found(db_session: Session, migrated_db: str) -> None:
    del migrated_db
    with pytest.raises(ContentNotFoundError):
        resolve_for_speech(
            db_session,
            key="does.not.exist",
            language=LanguageCode.ENGLISH,
            environment="production",
            allow_draft_content=False,
        )


def test_draft_only_content_is_refused_by_default(db_session: Session, migrated_db: str) -> None:
    del migrated_db
    item = ContentItem(key="some.draft.item", kind="script")
    db_session.add(item)
    db_session.flush()
    create_draft_version(
        db_session, content_id=item.id, language=LanguageCode.ENGLISH, body="Draft."
    )

    with pytest.raises(NoApprovedContentError):
        resolve_for_speech(
            db_session,
            key="some.draft.item",
            language=LanguageCode.ENGLISH,
            environment="production",
            allow_draft_content=False,
        )


def test_draft_content_is_returned_in_development_with_the_flag_on(
    db_session: Session, migrated_db: str
) -> None:
    del migrated_db
    item = ContentItem(key="some.draft.item", kind="script")
    db_session.add(item)
    db_session.flush()
    create_draft_version(
        db_session, content_id=item.id, language=LanguageCode.ENGLISH, body="Draft."
    )

    resolved = resolve_for_speech(
        db_session,
        key="some.draft.item",
        language=LanguageCode.ENGLISH,
        environment="development",
        allow_draft_content=True,
    )

    assert resolved.body == "Draft."


def test_a_language_with_no_seeded_translation_raises_not_a_silent_fallback(
    db_session: Session, migrated_db: str
) -> None:
    """2026-09-09: machine-translated mr/hi is now seeded for every
    non-clinical-placeholder key (see content_service.seed's module
    docstring), but clinical_placeholders.py's keys deliberately stay
    English-only pending clinician authorship. Resolving one of those in
    mr/hi must still fail loudly, never fall back to English."""
    del migrated_db
    seed_all(db_session)

    for language in (LanguageCode.MARATHI, LanguageCode.HINDI):
        with pytest.raises(NoApprovedContentError):
            resolve_for_speech(
                db_session,
                key="emergency.chest_pain",
                language=language,
                environment="development",
                allow_draft_content=True,
            )


def test_the_language_handshake_has_draft_mr_and_hi_translation(
    db_session: Session, migrated_db: str
) -> None:
    """CV-10's content gap is closed for dev/demo use: for most patients
    (preferred_language mr/hi), this is the very first line a real call plays
    for them, and machine-translated draft copy now lets it resolve in a
    draft-content-allowed environment. It is still draft, not clinician/
    native-speaker approved — see test_a_draft_emergency_script_cannot_be_spoken_in_production
    for the mirror-image production-lockout behaviour that still applies."""
    del migrated_db
    seed_all(db_session)

    for language in (LanguageCode.MARATHI, LanguageCode.HINDI):
        resolved = resolve_for_speech(
            db_session,
            key="language_handshake.confirm",
            language=language,
            environment="development",
            allow_draft_content=True,
        )
        assert resolved.approval_state == ContentApprovalState.DRAFT
        assert resolved.body

        with pytest.raises(NoApprovedContentError):
            resolve_for_speech(
                db_session,
                key="language_handshake.confirm",
                language=language,
                environment="production",
                allow_draft_content=False,
            )


def test_a_draft_emergency_script_cannot_be_spoken_in_production(
    db_session: Session, migrated_db: str
) -> None:
    """The test the task explicitly requires: the seeded emergency-script
    placeholder (draft, clinical content pending) must never reach a patient
    in production — with or without ALLOW_DRAFT_CONTENT set."""
    del migrated_db
    seed_all(db_session)
    emergency_key = next(item.key for item in CLINICAL_ITEMS if item.key == "emergency.chest_pain")

    # The ordinary path: production never sees draft content anyway.
    with pytest.raises(NoApprovedContentError):
        resolve_for_speech(
            db_session,
            key=emergency_key,
            language=LanguageCode.ENGLISH,
            environment="production",
            allow_draft_content=False,
        )

    # The dangerous path someone might try to force: even asking to bypass the
    # gate is refused loudly, before the content lookup ever happens.
    with pytest.raises(DraftContentNotAllowedError):
        resolve_for_speech(
            db_session,
            key=emergency_key,
            language=LanguageCode.ENGLISH,
            environment="production",
            allow_draft_content=True,
        )


def test_the_same_draft_emergency_script_is_reachable_in_real_development(
    db_session: Session, migrated_db: str
) -> None:
    """The flip side: the dev-only override must actually work when the
    environment genuinely is development — otherwise nobody could ever
    listen to draft content locally to review it."""
    del migrated_db
    seed_all(db_session)

    resolved = resolve_for_speech(
        db_session,
        key="emergency.chest_pain",
        language=LanguageCode.ENGLISH,
        environment="development",
        allow_draft_content=True,
    )

    assert resolved.approval_state == ContentApprovalState.DRAFT
    assert resolved.body


class TestRenderText:
    def test_fills_declared_variables(self, db_session: Session, migrated_db: str) -> None:
        del migrated_db
        item = ContentItem(key="medication.reminder", kind="reminder")
        db_session.add(item)
        db_session.flush()
        version = create_draft_version(
            db_session,
            content_id=item.id,
            language=LanguageCode.ENGLISH,
            body="Take your {medication_name} at {time}.",
            variables=["medication_name", "time"],
        )
        publish_content_version(
            db_session,
            version,
            approved_by="Dr. Test",
            tts_provider=_FakeTTSProvider(),
            audio_store=_FakeAudioStore(),
        )
        resolved = resolve_for_speech(
            db_session,
            key="medication.reminder",
            language=LanguageCode.ENGLISH,
            environment="production",
            allow_draft_content=False,
        )

        text = render_text(resolved, {"medication_name": "Metoprolol", "time": "8am"})

        assert text == "Take your Metoprolol at 8am."

    def test_raises_on_an_undeclared_variable(self) -> None:
        resolved = _resolved_content(body="Hello.", variables=())

        with pytest.raises(UndeclaredVariableError):
            render_text(resolved, {"unexpected": "value"})

    def test_raises_when_a_declared_variable_is_missing(self) -> None:
        resolved = _resolved_content(
            body="Take your {medication_name}.", variables=("medication_name",)
        )

        with pytest.raises(UndeclaredVariableError):
            render_text(resolved, {})
