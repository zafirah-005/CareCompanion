"""care_progress_daily: row-level security (DB-05 follow-up)

Migration 0005's own docstring flagged this: RLS was deliberately left off
``care_progress_daily`` because nothing surfaced it directly in the dashboard
yet — "flag the notifications/care_progress_daily gap for a follow-up if a
later phase surfaces them directly in the dashboard." PR-01's
``GET /dashboard/patients/{id}/progress`` and ``GET /dashboard/decline-review``
are exactly that later phase, so this closes the gap the same way: a one-hop
``patient_id`` predicate, identical in shape to every other
``_PATIENT_SCOPED_TABLES`` policy from 0005.

Revision ID: 0006
Revises: 0005
Create Date: 2026-09-18
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "care_progress_daily"
_POLICY = f"{_TABLE}_facility_isolation"
_PREDICATE = (
    "patient_id IN (SELECT id FROM patients WHERE "
    "facility_id = current_setting('app.current_facility_id', true)::uuid)"
)


def upgrade() -> None:
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {_POLICY} ON {_TABLE} FOR ALL USING ({_PREDICATE}) WITH CHECK ({_PREDICATE})")


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {_POLICY} ON {_TABLE}")
    op.execute(f"ALTER TABLE {_TABLE} DISABLE ROW LEVEL SECURITY")
