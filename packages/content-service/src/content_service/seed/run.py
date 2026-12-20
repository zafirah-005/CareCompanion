"""``seed_all`` — idempotent: re-running it against an already-seeded database
adds nothing new (skips a key that already has any version), so it's safe to
call from a script or a test fixture without checking state first.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import LanguageCode
from care_api.db.models import ContentVersion
from content_service.items import create_content_item, get_content_item_by_key
from content_service.seed import (
    appointments,
    checkin,
    clinical_placeholders,
    closing,
    greetings,
    language,
    lifestyle,
    medication,
    progress_summary,
    refusals,
    reminders,
    symptoms,
    vitals,
)
from content_service.versions import create_draft_version

_MODULES = (
    greetings,
    language,
    checkin,
    symptoms,
    reminders,
    medication,
    vitals,
    lifestyle,
    appointments,
    progress_summary,
    closing,
    refusals,
    clinical_placeholders,
)


def seed_all(session: Session) -> None:
    for module in _MODULES:
        for entry in module.ITEMS:
            item = get_content_item_by_key(session, entry.key)
            if item is None:
                item = create_content_item(session, key=entry.key, kind=entry.kind)

            for content_language, body in (
                (LanguageCode.ENGLISH, entry.body),
                (LanguageCode.MARATHI, entry.body_mr),
                (LanguageCode.HINDI, entry.body_hi),
            ):
                if body is None:
                    continue

                already_seeded = session.execute(
                    select(ContentVersion.id).where(
                        ContentVersion.content_id == item.id,
                        ContentVersion.language == content_language,
                    )
                ).first()
                if already_seeded is not None:
                    continue

                create_draft_version(
                    session,
                    content_id=item.id,
                    language=content_language,
                    body=body,
                    variables=entry.variables,
                )
