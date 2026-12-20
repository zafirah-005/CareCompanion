"""No-database checks that the ORM layer mirrors db/schema.sql."""

from __future__ import annotations

import pathlib

import pytest
from sqlalchemy import DateTime, Engine
from sqlalchemy.orm import Session, sessionmaker

from care_api.config import Settings, _find_dotenv, get_settings
from care_api.db import Base, make_engine, make_session_factory
from care_api.db.enums import PG_ENUMS, LanguageCode, pg_enum
from care_api.db.models import AuditLog

# Every CREATE TABLE in db/schema.sql except the audit_log_default partition.
EXPECTED_TABLES = {
    "facilities",
    "users",
    "patients",
    "caregivers",
    "consents",
    "care_programmes",
    "medications",
    "medication_schedules",
    "dose_events",
    "care_activities",
    "activity_events",
    "vitals_config",
    "vital_readings",
    "appointments",
    "symptoms_config",
    "symptom_reports",
    "call_attempts",
    "call_turns",
    "content_items",
    "content_versions",
    "content_audio",
    "content_gaps",
    "rules",
    "rule_versions",
    "alerts",
    "alert_events",
    "notifications",
    "care_progress_daily",
    "call_schedules",  # migration 0008: the dev-only call scheduler
    "audit_log",
}

EXPECTED_PG_ENUMS = {
    "language_code",
    "programme_status",
    "consent_purpose",
    "consent_state",
    "dose_state",
    "capture_state",
    "symptom_trend",
    "call_direction",
    "call_disposition",
    "alert_severity",
    "alert_state",
    "rule_scope_kind",
    "appointment_state",
    "content_approval_state",
}


def test_every_schema_table_is_modelled() -> None:
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_pg_enums_match_schema() -> None:
    names = {name for _py, name in PG_ENUMS}
    assert names == EXPECTED_PG_ENUMS


def test_pg_enum_emits_values_not_member_names() -> None:
    col_type = pg_enum(LanguageCode, "language_code")
    assert col_type.name == "language_code"
    # `.enums` are the stored strings: PG values ('mr'), not member names ('MARATHI').
    assert sorted(col_type.enums) == ["en", "hi", "mr"]


def test_audit_log_is_range_partitioned_and_keyless() -> None:
    # GV-03: RANGE-partitioned by month, composite PK, no foreign keys.
    opts = AuditLog.__table__.dialect_options["postgresql"]
    assert opts["partition_by"] == "RANGE (occurred_at)"
    assert {c.name for c in AuditLog.__table__.primary_key} == {"id", "occurred_at"}
    assert list(AuditLog.__table__.foreign_keys) == []


def test_engine_and_session_factory_build_without_connecting() -> None:
    engine = make_engine("postgresql+psycopg://u:p@localhost:5432/db")
    assert isinstance(engine, Engine)
    factory = make_session_factory(engine)
    assert isinstance(factory, sessionmaker)
    assert issubclass(factory.class_, Session)
    engine.dispose()


def test_settings_alembic_url_prefers_migration_url(monkeypatch: pytest.MonkeyPatch) -> None:
    # _env_file=None keeps this hermetic — ignore any real .env on the machine.
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://app@localhost/db")
    monkeypatch.setenv("DATABASE_URL_MIGRATIONS", "postgresql+psycopg://owner@localhost/db")
    assert Settings(_env_file=None).alembic_url == "postgresql+psycopg://owner@localhost/db"

    monkeypatch.delenv("DATABASE_URL_MIGRATIONS")
    # Falls back to the application URL when no migration URL is configured.
    assert Settings(_env_file=None).alembic_url == "postgresql+psycopg://app@localhost/db"


def test_get_settings_is_cached() -> None:
    assert get_settings() is get_settings()


def test_find_dotenv_walks_up_to_the_nearest_file(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "proj"
    nested = root / "packages" / "care-api"
    nested.mkdir(parents=True)
    (root / ".env").write_text("X=1", encoding="utf-8")
    monkeypatch.chdir(nested)  # nested and packages/ have no .env; proj/ does

    assert _find_dotenv() == root / ".env"


def test_every_timestamp_column_is_timezone_aware() -> None:
    # Convention (CLAUDE.md): store times in UTC — so every DateTime is timestamptz.
    offenders = [
        f"{table.name}.{column.name}"
        for table in Base.metadata.tables.values()
        for column in table.columns
        if isinstance(column.type, DateTime) and not column.type.timezone
    ]
    assert offenders == []
