"""content approval workflow

Corrects 0001's ``content_versions`` shape, which assumed every version was
already approved (``approved_by``/``approved_at`` were ``NOT NULL``). This adds
an explicit ``approval_state`` (``draft`` | ``approved``), makes those two
columns nullable, and enforces "required for 'approved'" with a CHECK
constraint rather than trusting the application layer alone.

Also adds ``content_audio``, the pre-rendered TTS cache — one row per
``(content_version_id, voice)`` — replacing the single ``content_versions.
audio_uri`` column, which couldn't hold more than one voice per version.

And adds a trigger enforcing "immutable once published": a *draft* row may
still be edited or deleted (drafts are meant to be iterated on before sign-
off), but any row with ``approval_state = 'approved'`` is permanently frozen —
the only way to change approved wording is a brand-new version row. Same
pattern as 0001's ``audit_log_no_update``, just conditional on the row's own
state rather than blanket.

Revision ID: 0002
Revises: 0001
Create Date: 2026-09-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.DateTime(timezone=True)
ENUM_NAME = "content_approval_state"
ENUM_VALUES = ("draft", "approved")
# The bare token, not the prefixed form — env.py's target_metadata carries
# Base's naming convention ("ck": "ck_%(table_name)s_%(constraint_name)s",
# db/base.py), which alembic applies on top of whatever name is given to BOTH
# op.create_check_constraint and op.drop_constraint. Passing the already-
# prefixed form to either would double it (confirmed empirically — it does).
CHECK_NAME_TOKEN = "approved_requires_by_and_at"
TRIGGER_FUNCTION = "content_versions_immutable_once_approved"
TRIGGER_NAME = "content_versions_no_update_once_approved"


def _id() -> sa.Column:
    return sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))


def upgrade() -> None:
    bind = op.get_bind()

    sa.Enum(*ENUM_VALUES, name=ENUM_NAME).create(bind, checkfirst=True)

    op.add_column(
        "content_versions",
        sa.Column(
            "approval_state",
            pg.ENUM(name=ENUM_NAME, create_type=False),
            nullable=False,
            server_default=sa.text(f"'draft'::{ENUM_NAME}"),
        ),
    )
    op.alter_column("content_versions", "approved_by", nullable=True)
    op.alter_column("content_versions", "approved_at", nullable=True)
    op.create_check_constraint(
        CHECK_NAME_TOKEN,
        "content_versions",
        "approval_state != 'approved' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)",
    )
    op.drop_column("content_versions", "audio_uri")

    op.create_table(
        "content_audio",
        _id(),
        sa.Column(
            "content_version_id", sa.Uuid(), sa.ForeignKey("content_versions.id"), nullable=False
        ),
        sa.Column("voice", sa.Text(), nullable=False),
        sa.Column("audio_uri", sa.Text(), nullable=False),
        sa.Column("rendered_at", TS, nullable=False, server_default=sa.text("now()")),
    )
    op.create_index(
        "content_audio_idx", "content_audio", ["content_version_id", "voice"], unique=True
    )

    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION {TRIGGER_FUNCTION}() RETURNS trigger
            LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.approval_state = 'approved' THEN
                RAISE EXCEPTION
                    'content_versions row % is approved and immutable; create a new version instead',
                    OLD.id
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END $$;
        """
    )
    op.execute(
        f"""
        CREATE OR REPLACE TRIGGER {TRIGGER_NAME}
            BEFORE UPDATE OR DELETE ON content_versions
            FOR EACH ROW EXECUTE FUNCTION {TRIGGER_FUNCTION}()
        """
    )


def downgrade() -> None:
    bind = op.get_bind()

    op.execute(f"DROP TRIGGER IF EXISTS {TRIGGER_NAME} ON content_versions")
    op.execute(f"DROP FUNCTION IF EXISTS {TRIGGER_FUNCTION}()")

    op.drop_index("content_audio_idx", table_name="content_audio")
    op.drop_table("content_audio")

    op.add_column("content_versions", sa.Column("audio_uri", sa.Text()))
    op.drop_constraint(CHECK_NAME_TOKEN, "content_versions", type_="check")

    # Lossy by design: the pre-0002 schema has no way to represent a draft (it
    # assumed every version was already approved, hence approved_by/approved_at
    # NOT NULL). A draft row has NULL in both, which would violate the NOT NULL
    # constraints we're about to re-impose below — there is no non-destructive
    # downgrade for a row that only exists because this migration's whole point
    # was letting unapproved content exist. Deleting it is the honest choice,
    # not a workaround.
    op.execute("DELETE FROM content_versions WHERE approval_state = 'draft'")

    op.alter_column("content_versions", "approved_at", nullable=False)
    op.alter_column("content_versions", "approved_by", nullable=False)
    op.drop_column("content_versions", "approval_state")

    sa.Enum(*ENUM_VALUES, name=ENUM_NAME).drop(bind, checkfirst=True)
