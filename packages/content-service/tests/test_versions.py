"""No network anywhere here — TTSProvider and AudioStore are both fakes."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from care_api.db.enums import ContentApprovalState, LanguageCode
from care_api.db.models import ContentAudio, ContentItem, ContentVersion
from content_service.versions import (
    AlreadyPublishedError,
    create_draft_version,
    publish_content_version,
)


class _FakeTTSProvider:
    name = "fake"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []  # (text, language, voice)

    def synthesize(self, text: str, *, language: str, voice: str):
        from providers.tts.base import SynthesisResult

        self.calls.append((text, language, voice))
        return SynthesisResult(audio=f"audio-for-{voice}".encode(), latency_ms=1.0)


class _FakeAudioStore:
    def __init__(self) -> None:
        self.saved: dict[str, bytes] = {}

    def save(self, content: bytes, *, key: str) -> str:
        self.saved[key] = content
        return f"fake://{key}"


@pytest.fixture
def content_item(db_session: Session, migrated_db: str) -> ContentItem:
    del migrated_db
    item = ContentItem(key="greeting.checkin_opening", kind="script")
    db_session.add(item)
    db_session.flush()
    return item


def test_create_draft_version_starts_at_version_1(
    db_session: Session, content_item: ContentItem
) -> None:
    version = create_draft_version(
        db_session, content_id=content_item.id, language=LanguageCode.ENGLISH, body="Hello."
    )

    assert version.version == 1
    assert version.approval_state == ContentApprovalState.DRAFT
    assert version.approved_by is None
    assert version.approved_at is None


def test_create_draft_version_increments_per_language(
    db_session: Session, content_item: ContentItem
) -> None:
    create_draft_version(
        db_session, content_id=content_item.id, language=LanguageCode.ENGLISH, body="v1"
    )
    second = create_draft_version(
        db_session, content_id=content_item.id, language=LanguageCode.ENGLISH, body="v2"
    )

    assert second.version == 2


def test_create_draft_version_numbers_each_language_independently(
    db_session: Session, content_item: ContentItem
) -> None:
    create_draft_version(
        db_session, content_id=content_item.id, language=LanguageCode.ENGLISH, body="en v1"
    )
    marathi_first = create_draft_version(
        db_session, content_id=content_item.id, language=LanguageCode.MARATHI, body="mr v1"
    )

    assert marathi_first.version == 1


def test_publish_sets_approval_fields(db_session: Session, content_item: ContentItem) -> None:
    version = create_draft_version(
        db_session, content_id=content_item.id, language=LanguageCode.ENGLISH, body="Hello."
    )

    published = publish_content_version(
        db_session,
        version,
        approved_by="Dr. Test Clinician",
        tts_provider=_FakeTTSProvider(),
        audio_store=_FakeAudioStore(),
    )

    assert published.approval_state == ContentApprovalState.APPROVED
    assert published.approved_by == "Dr. Test Clinician"
    assert published.approved_at is not None


def test_publish_renders_audio_for_every_voice_when_there_are_no_variables(
    db_session: Session, content_item: ContentItem
) -> None:
    version = create_draft_version(
        db_session, content_id=content_item.id, language=LanguageCode.ENGLISH, body="Hello."
    )
    tts = _FakeTTSProvider()
    store = _FakeAudioStore()

    publish_content_version(
        db_session,
        version,
        approved_by="Dr. Test",
        tts_provider=tts,
        audio_store=store,
        voices=("anushka", "meera"),
    )

    assert tts.calls == [("Hello.", "en", "anushka"), ("Hello.", "en", "meera")]
    rows = (
        db_session.execute(
            select(ContentAudio.voice).where(ContentAudio.content_version_id == version.id)
        )
        .scalars()
        .all()
    )
    assert sorted(rows) == ["anushka", "meera"]


def test_publish_skips_audio_rendering_when_the_version_has_variables(
    db_session: Session, content_item: ContentItem
) -> None:
    version = create_draft_version(
        db_session,
        content_id=content_item.id,
        language=LanguageCode.ENGLISH,
        body="Take your {medication_name}.",
        variables=["medication_name"],
    )
    tts = _FakeTTSProvider()

    publish_content_version(
        db_session, version, approved_by="Dr. Test", tts_provider=tts, audio_store=_FakeAudioStore()
    )

    assert tts.calls == []
    rows = db_session.execute(
        select(ContentAudio.id).where(ContentAudio.content_version_id == version.id)
    ).all()
    assert rows == []


def test_publish_twice_raises_already_published(
    db_session: Session, content_item: ContentItem
) -> None:
    version = create_draft_version(
        db_session, content_id=content_item.id, language=LanguageCode.ENGLISH, body="Hello."
    )
    publish_content_version(
        db_session,
        version,
        approved_by="Dr. Test",
        tts_provider=_FakeTTSProvider(),
        audio_store=_FakeAudioStore(),
    )

    with pytest.raises(AlreadyPublishedError):
        publish_content_version(
            db_session,
            version,
            approved_by="Dr. Test",
            tts_provider=_FakeTTSProvider(),
            audio_store=_FakeAudioStore(),
        )


def test_editing_an_approved_row_is_blocked_by_the_db_trigger(
    db_session: Session, content_item: ContentItem
) -> None:
    version = create_draft_version(
        db_session, content_id=content_item.id, language=LanguageCode.ENGLISH, body="Hello."
    )
    publish_content_version(
        db_session,
        version,
        approved_by="Dr. Test",
        tts_provider=_FakeTTSProvider(),
        audio_store=_FakeAudioStore(),
    )

    version.body = "Rewritten after approval."
    with pytest.raises(IntegrityError, match="approved and immutable"):
        db_session.flush()


def test_deleting_an_approved_row_is_blocked_by_the_db_trigger(
    db_session: Session, content_item: ContentItem
) -> None:
    version = create_draft_version(
        db_session, content_id=content_item.id, language=LanguageCode.ENGLISH, body="Hello."
    )
    publish_content_version(
        db_session,
        version,
        approved_by="Dr. Test",
        tts_provider=_FakeTTSProvider(),
        audio_store=_FakeAudioStore(),
    )

    db_session.delete(version)
    with pytest.raises(IntegrityError, match="approved and immutable"):
        db_session.flush()


def test_editing_a_draft_row_is_still_allowed(
    db_session: Session, content_item: ContentItem
) -> None:
    version = create_draft_version(
        db_session, content_id=content_item.id, language=LanguageCode.ENGLISH, body="Draft wording."
    )

    version.body = "Refined draft wording."
    db_session.flush()  # must not raise

    reloaded = db_session.get(ContentVersion, version.id)
    assert reloaded is not None
    assert reloaded.body == "Refined draft wording."


def test_check_constraint_rejects_approved_without_approved_by(
    db_session: Session, content_item: ContentItem
) -> None:
    bad = ContentVersion(
        content_id=content_item.id,
        version=1,
        language=LanguageCode.ENGLISH,
        body="x",
        variables=[],
        approval_state=ContentApprovalState.APPROVED,
        approved_by=None,
        approved_at=None,
    )
    db_session.add(bad)
    with pytest.raises(IntegrityError, match="ck_content_versions"):
        db_session.flush()
