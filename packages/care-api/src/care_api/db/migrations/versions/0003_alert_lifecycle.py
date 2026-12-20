"""alert lifecycle: hot-rule content key, unique rule keys

Two corrections needed to wire the alert lifecycle and the in-call hot path
(3.2):

* ``rules.key`` had no uniqueness constraint. rules-engine's pure
  ``evaluate()`` (packages/rules-engine) keys a rule by its ``rule_id: str``
  (the human key, e.g. "breathlessness-worsening") — two ``rules`` rows
  sharing a key would silently collide there. Never actually exercised until
  now because nothing wrote rule_versions yet.

* ``rule_versions.emergency_content_key`` (new, nullable): which
  content-library key's script to play verbatim when a ``hot`` rule fires
  mid-call (ES-03 / CLAUDE.md's Layer-2 boundary — voice-runner must never
  decide what to say, only look up what the rule author declared). A CHECK
  constraint requires it whenever ``hot = true`` and forbids it otherwise (a
  non-hot rule has no in-call script to play).

Revision ID: 0003
Revises: 0002
Create Date: 2026-09-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECK_NAME_TOKEN = "hot_requires_emergency_content_key"


def upgrade() -> None:
    op.create_unique_constraint("uq_rules_key", "rules", ["key"])

    op.add_column("rule_versions", sa.Column("emergency_content_key", sa.Text(), nullable=True))
    op.create_check_constraint(
        CHECK_NAME_TOKEN,
        "rule_versions",
        "(hot AND emergency_content_key IS NOT NULL) OR (NOT hot AND emergency_content_key IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(CHECK_NAME_TOKEN, "rule_versions", type_="check")
    op.drop_column("rule_versions", "emergency_content_key")
    op.drop_constraint("uq_rules_key", "rules", type_="unique")
