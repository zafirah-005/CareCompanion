"""Adding wording (always ``draft``) and publishing it (approve — sets the
approval fields and, for variable-free content, renders the pre-rendered TTS
audio cache). "A change creates a new version" is enforced by there being no
in-place edit function here at all: ``create_draft_version`` always writes
``version = max(existing) + 1`` for the same ``(content_id, language)``.
"""

from __future__ import annotations

import datetime
import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from care_api.db.enums import ContentApprovalState, LanguageCode
from care_api.db.models import ContentAudio, ContentVersion
from content_service.audio_store import AudioStore
from providers.tts.base import TTSProvider

#: Sarvam's default voice (matches voice-runner's pipeline.py). The product
#: hasn't decided on multiple voice personas yet (docs/status.md) — one
#: configured voice is the honest starting point, not an invented catalog.
DEFAULT_VOICES: tuple[str, ...] = ("anushka",)


class AlreadyPublishedError(Exception):
    """``publish_content_version`` was called on a row that's already approved
    — immutability means there's no re-publishing; create a new version instead."""


def create_draft_version(
    session: Session,
    *,
    content_id: uuid.UUID,
    language: LanguageCode,
    body: str,
    variables: Sequence[str] = (),
) -> ContentVersion:
    current_max = session.execute(
        select(func.max(ContentVersion.version)).where(
            ContentVersion.content_id == content_id, ContentVersion.language == language
        )
    ).scalar_one()

    version = ContentVersion(
        content_id=content_id,
        version=(current_max or 0) + 1,
        language=language,
        body=body,
        variables=list(variables),
        approval_state=ContentApprovalState.DRAFT,
    )
    session.add(version)
    session.flush()
    return version


def publish_content_version(
    session: Session,
    content_version: ContentVersion,
    *,
    approved_by: str,
    tts_provider: TTSProvider,
    audio_store: AudioStore,
    voices: Sequence[str] = DEFAULT_VOICES,
) -> ContentVersion:
    if content_version.approval_state == ContentApprovalState.APPROVED:
        raise AlreadyPublishedError(
            f"content_version {content_version.id} is already approved; "
            "create a new version instead of re-publishing"
        )

    content_version.approval_state = ContentApprovalState.APPROVED
    content_version.approved_by = approved_by
    content_version.approved_at = datetime.datetime.now(datetime.UTC)
    session.flush()

    # prompts.md 2.2: "voice-runner... only calls TTS for dynamically-filled
    # utterances" -> only variable-free content is worth pre-rendering; a
    # templated version is still approved, just synthesized live at call time.
    if not content_version.variables:
        for voice in voices:
            result = tts_provider.synthesize(
                content_version.body, language=content_version.language.value, voice=voice
            )
            uri = audio_store.save(result.audio, key=f"{content_version.id}/{voice}")
            session.add(
                ContentAudio(content_version_id=content_version.id, voice=voice, audio_uri=uri)
            )
        session.flush()

    return content_version
