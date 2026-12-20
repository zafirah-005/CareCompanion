"""call_disposition: add 'skipped_deferred'

3.3 (scheduler): a "don't call now" request skips a call attempt without
placing it, same as skipped_dnd/skipped_no_consent already do (CM-07: every
attempt gets a disposition, including ones we chose not to place) — needs its
own value so it's distinguishable from those in the call history and from a
rules-engine contact-failure fact.

Revision ID: 0004
Revises: 0003
Create Date: 2026-09-10
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE call_disposition ADD VALUE IF NOT EXISTS 'skipped_deferred'")


def downgrade() -> None:
    # PostgreSQL has no ALTER TYPE ... DROP VALUE; a downgrade would require
    # rebuilding the enum type. Not worth it for an additive value nothing
    # else depends on structurally.
    pass
