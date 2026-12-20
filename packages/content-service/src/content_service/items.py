"""Content items: the (key, kind) pair every version hangs off. ``key`` is
what a dialogue-engine ``NodeSpec.prompt_key`` names (packages/dialogue-engine/
src/dialogue_engine/graph.py); ``kind`` is descriptive only (question | reminder
| answer | script — see db/schema.sql's comment), not enforced by a CHECK.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.models import ContentItem


def create_content_item(session: Session, *, key: str, kind: str) -> ContentItem:
    item = ContentItem(key=key, kind=kind)
    session.add(item)
    session.flush()
    return item


def get_content_item_by_key(session: Session, key: str) -> ContentItem | None:
    return session.execute(select(ContentItem).where(ContentItem.key == key)).scalar_one_or_none()
