"""care_programmes: withdrawn_at (4.3)

Programme completion (end date / care-team instruction) and consent
withdrawal both stop scheduling the same way, but they are not the same
event: ``completed_at`` already exists for "ran its full course."
Withdrawal (voice_contact or data_processing consent revoked while active)
needs its own terminal timestamp rather than overloading ``completed_at``
for a different reason a programme stopped.

Revision ID: 0007
Revises: 0006
Create Date: 2026-09-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "care_programmes", sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("care_programmes", "withdrawn_at")
