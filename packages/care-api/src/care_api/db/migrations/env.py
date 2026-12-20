"""Alembic environment.

The URL comes from care_api.config so Alembic always connects as the table owner
(DATABASE_URL_MIGRATIONS), the role permitted to run GRANT / REVOKE / CREATE ROLE.
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from care_api.config import get_settings
from care_api.db import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

config.set_main_option("sqlalchemy.url", get_settings().alembic_url)

target_metadata = Base.metadata

# Reflected-only objects that must never show up as autogenerate diffs.
_IGNORED_TABLES = {"audit_log_default"}  # a RANGE partition of audit_log, not a model


def _include_object(obj, name, type_, reflected, compare_to):  # noqa: ANN001, ANN202
    if type_ == "table" and name in _IGNORED_TABLES:
        return False
    return True


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        include_object=_include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            include_object=_include_object,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
