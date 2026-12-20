from __future__ import annotations

from sqlalchemy.orm import Session

from content_service.items import create_content_item, get_content_item_by_key


def test_create_content_item_returns_it(db_session: Session, migrated_db: str) -> None:
    del migrated_db

    item = create_content_item(db_session, key="greeting.checkin_opening", kind="script")

    assert item.key == "greeting.checkin_opening"
    assert item.kind == "script"
    assert item.id is not None


def test_get_content_item_by_key_finds_a_created_item(
    db_session: Session, migrated_db: str
) -> None:
    del migrated_db
    created = create_content_item(db_session, key="checkin.closing", kind="script")

    found = get_content_item_by_key(db_session, "checkin.closing")

    assert found is not None
    assert found.id == created.id


def test_get_content_item_by_key_returns_none_for_an_unknown_key(
    db_session: Session, migrated_db: str
) -> None:
    del migrated_db

    assert get_content_item_by_key(db_session, "does.not.exist") is None
