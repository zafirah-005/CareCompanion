"""The Layer 2 boundary: the ONLY sanctioned way to get what to actually say
to a patient. dialogue-engine nodes carry a ``prompt_key``
(packages/dialogue-engine/src/dialogue_engine/graph.py::NodeSpec.prompt_key) —
this module is what resolves it.

CLAUDE.md: "Let model output reach the patient without passing through the
approved content library" is on the list of things never to do in this repo.
This is that content library's read path — nothing else in the codebase should
read ``content_versions`` directly to decide what to speak.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import ContentApprovalState, LanguageCode
from care_api.db.models import ContentItem, ContentVersion
from content_service.config import check_draft_content_flag


class ContentNotFoundError(Exception):
    """No content_item exists for the given key at all."""


class NoApprovedContentError(Exception):
    """The key exists, but there is no usable version for the requested
    language: either no version exists at all in that language (e.g. every
    mr/hi row for the current English-only seed — a missing translation must
    fail loudly, never fall back to another language), or one exists but only
    as a draft and drafts aren't allowed here."""


class UndeclaredVariableError(Exception):
    """A variable was supplied that the content version didn't declare, or a
    declared variable was not supplied. CLAUDE.md: "Rendered output is
    validated against the template's allowed variable set before it reaches
    TTS" — this is that validation."""


@dataclass(frozen=True)
class ResolvedContent:
    content_version_id: uuid.UUID
    key: str
    version: int
    language: LanguageCode
    body: str
    variables: tuple[str, ...]
    approval_state: ContentApprovalState


def resolve_for_speech(
    session: Session,
    *,
    key: str,
    language: LanguageCode,
    environment: str,
    allow_draft_content: bool,
) -> ResolvedContent:
    """Returns the latest APPROVED version for ``(key, language)``, unless
    ``allow_draft_content=True`` (dev-only — see ``content_service.config``),
    in which case the latest version of *any* approval state is returned so a
    draft can be heard for local testing. Never falls back to another
    language or an older approved version silently."""
    check_draft_content_flag(allow_draft_content=allow_draft_content, environment=environment)

    item = session.execute(select(ContentItem).where(ContentItem.key == key)).scalar_one_or_none()
    if item is None:
        raise ContentNotFoundError(f"no content item for key={key!r}")

    stmt = (
        select(ContentVersion)
        .where(ContentVersion.content_id == item.id, ContentVersion.language == language)
        .order_by(ContentVersion.version.desc())
    )
    versions = session.execute(stmt).scalars().all()

    if allow_draft_content:
        candidate = versions[0] if versions else None
    else:
        candidate = next(
            (v for v in versions if v.approval_state == ContentApprovalState.APPROVED), None
        )

    if candidate is None:
        kind = "content" if allow_draft_content else "approved content"
        raise NoApprovedContentError(f"no {kind} for key={key!r} language={language.value!r}")

    return ResolvedContent(
        content_version_id=candidate.id,
        key=key,
        version=candidate.version,
        language=candidate.language,
        body=candidate.body,
        variables=tuple(candidate.variables),
        approval_state=candidate.approval_state,
    )


def render_text(resolved: ResolvedContent, variables: dict[str, str] | None = None) -> str:
    variables = variables or {}
    supplied, declared = set(variables), set(resolved.variables)
    if supplied != declared:
        raise UndeclaredVariableError(
            f"key={resolved.key!r} declares variables {sorted(declared)}; got {sorted(supplied)}"
        )
    return resolved.body.format(**variables)
