"""call_schedules: dev-only scheduled calling

One row per patient: when the lightweight dev scheduler should ring them, off by
default. Row-level security the same way as every other patient-scoped table
(0005/0006): a one-hop ``patient_id`` predicate.

Revision ID: 0008
Revises: 0007
Create Date: 2026-10-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "call_schedules"
_POLICY = f"{_TABLE}_facility_isolation"
_PREDICATE = (
    "patient_id IN (SELECT id FROM patients WHERE "
    "facility_id = current_setting('app.current_facility_id', true)::uuid)"
)


def upgrade() -> None:
    ts = sa.DateTime(timezone=True)
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patients.id"), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("daily_time", sa.Time(), nullable=True),
        sa.Column("once_at", ts, nullable=True),
        sa.Column("attempts_date", sa.Date(), nullable=True),
        sa.Column("attempts_today", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_attempt_at", ts, nullable=True),
        sa.Column("last_message", sa.Text(), nullable=True),
        sa.Column("created_at", ts, nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", ts, nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("call_schedules_patient_idx", _TABLE, ["patient_id"], unique=True)
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {_POLICY} ON {_TABLE} FOR ALL "
        f"USING ({_PREDICATE}) WITH CHECK ({_PREDICATE})"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {_POLICY} ON {_TABLE}")
    op.drop_table(_TABLE)
