"""initial schema

Turns db/schema.sql into the first migration for care-api: extensions, the 13
PostgreSQL ENUM types, 28 tables, the RANGE-partitioned audit_log, and the
append-only enforcement on audit_log (dedicated care_app role with SELECT/INSERT
only, plus a BEFORE UPDATE OR DELETE trigger).

Revision ID: 0001
Revises:
Create Date: 2026-08-31
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.DateTime(timezone=True)

# name -> ordered values. Must match db/schema.sql and care_api.db.enums exactly.
ENUMS: list[tuple[str, tuple[str, ...]]] = [
    ("language_code", ("mr", "hi", "en")),
    ("programme_status", ("draft", "active", "paused", "completed", "withdrawn")),
    (
        "consent_purpose",
        ("voice_contact", "call_recording", "data_processing", "caregiver_disclosure"),
    ),
    ("consent_state", ("granted", "withdrawn")),
    ("dose_state", ("pending", "taken", "missed", "deferred")),
    ("capture_state", ("value", "refused", "not_captured")),
    ("symptom_trend", ("improved", "unchanged", "worsened", "new", "unknown")),
    ("call_direction", ("outbound", "inbound")),
    (
        "call_disposition",
        (
            "completed",
            "partial",
            "no_answer",
            "busy",
            "unreachable",
            "wrong_person",
            "declined",
            "disconnected",
            "skipped_dnd",
            "skipped_no_consent",
        ),
    ),
    ("alert_severity", ("critical", "high", "medium", "info")),
    ("alert_state", ("open", "acknowledged", "actioned", "closed")),
    ("rule_scope_kind", ("global", "cohort", "patient")),
    (
        "appointment_state",
        (
            "scheduled",
            "confirmed",
            "declined",
            "uncertain",
            "attended",
            "missed",
            "reschedule_requested",
        ),
    ),
]

# Tables in creation order (== reverse drop order). call_attempts precedes the
# four tables that carry a nullable call_id FK to it, so no post-hoc ALTER TABLE.
TABLES_IN_ORDER: tuple[str, ...] = (
    "facilities",
    "users",
    "patients",
    "caregivers",
    "consents",
    "care_programmes",
    "medications",
    "medication_schedules",
    "care_activities",
    "vitals_config",
    "symptoms_config",
    "appointments",
    "content_items",
    "content_versions",
    "rules",
    "rule_versions",
    "call_attempts",
    "dose_events",
    "activity_events",
    "vital_readings",
    "symptom_reports",
    "call_turns",
    "content_gaps",
    "alerts",
    "alert_events",
    "notifications",
    "care_progress_daily",
)

APP_ROLE = "care_app"


def _enum(type_name: str) -> pg.ENUM:
    """Reference an already-created PG enum type by name (no CREATE TYPE)."""
    return pg.ENUM(name=type_name, create_type=False)


def _id() -> sa.Column:
    return sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _created_at() -> sa.Column:
    return sa.Column("created_at", TS, nullable=False, server_default=sa.text("now()"))


def upgrade() -> None:
    bind = op.get_bind()

    op.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto"')
    op.execute('CREATE EXTENSION IF NOT EXISTS "citext"')

    for name, values in ENUMS:
        sa.Enum(*values, name=name).create(bind, checkfirst=True)

    # ----------------------------------------------------------------- people
    op.create_table(
        "facilities",
        _id(),
        sa.Column("name", sa.Text(), nullable=False),
        _created_at(),
    )

    op.create_table(
        "users",  # care-team members, not patients
        _id(),
        sa.Column("facility_id", sa.Uuid(), sa.ForeignKey("facilities.id"), nullable=False),
        sa.Column("full_name", sa.Text(), nullable=False),
        sa.Column("email", pg.CITEXT()),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        _created_at(),
    )

    op.create_table(
        "patients",
        _id(),
        sa.Column("facility_id", sa.Uuid(), sa.ForeignKey("facilities.id"), nullable=False),
        sa.Column("full_name", sa.Text(), nullable=False),
        sa.Column("date_of_birth", sa.Date()),
        sa.Column("phone_e164", sa.Text(), nullable=False),
        sa.Column("preferred_language", _enum("language_code"), nullable=False),
        sa.Column("diagnosis", sa.Text()),
        sa.Column("discharged_on", sa.Date()),
        sa.Column("treating_user_id", sa.Uuid(), sa.ForeignKey("users.id")),
        _created_at(),
    )
    # CV-01: an inbound number must resolve to exactly one patient.
    op.create_index("patients_phone_active_idx", "patients", ["phone_e164"], unique=True)

    op.create_table(
        "caregivers",
        _id(),
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patients.id"), nullable=False),
        sa.Column("full_name", sa.Text(), nullable=False),
        sa.Column("relationship", sa.Text(), nullable=False),
        sa.Column("phone_e164", sa.Text(), nullable=False),
        sa.Column("preferred_language", _enum("language_code")),
        # GV-02: what this individual may receive — never assume "all".
        sa.Column(
            "authorised_categories",
            pg.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        _created_at(),
    )

    # ---------------------------------------------------------------- consent
    # ON-04 / PL-03 / PL-04: one row per PURPOSE, independently withdrawable.
    op.create_table(
        "consents",
        _id(),
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patients.id"), nullable=False),
        sa.Column("purpose", _enum("consent_purpose"), nullable=False),
        sa.Column("state", _enum("consent_state"), nullable=False),
        sa.Column("granted_at", TS),
        sa.Column("withdrawn_at", TS),
        sa.Column("notice_version", sa.Text(), nullable=False),
        sa.Column("notice_language", _enum("language_code"), nullable=False),
        sa.Column("captured_by_user_id", sa.Uuid(), sa.ForeignKey("users.id")),
        _created_at(),
    )
    # Exactly one row per (patient, purpose) — CURRENT state, updated in place.
    # History lives in audit_log (GV-04), not here.
    op.create_index("consents_current_idx", "consents", ["patient_id", "purpose"], unique=True)

    # -------------------------------------------------------------- care plan
    op.create_table(
        "care_programmes",
        _id(),
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patients.id"), nullable=False),
        sa.Column(
            "status", _enum("programme_status"), nullable=False, server_default=sa.text("'draft'")
        ),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=False),
        sa.Column("call_config", pg.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column(
            "activated_components",
            pg.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column(
            "progress_weights", pg.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column("activated_at", TS),
        sa.Column("completed_at", TS),
        _created_at(),
    )

    op.create_table(
        "medications",
        _id(),
        sa.Column("programme_id", sa.Uuid(), sa.ForeignKey("care_programmes.id"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("spoken_names", pg.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("form", sa.Text()),
        _created_at(),
    )

    # MD-09: EFFECTIVE-DATED. A prescription change is a new row.
    op.create_table(
        "medication_schedules",
        _id(),
        sa.Column("medication_id", sa.Uuid(), sa.ForeignKey("medications.id"), nullable=False),
        sa.Column("quantity", sa.Text(), nullable=False),
        sa.Column("times_of_day", pg.ARRAY(sa.Time()), nullable=False),
        sa.Column(
            "deferral_window_minutes", sa.Integer(), nullable=False, server_default=sa.text("60")
        ),
        sa.Column("max_deferrals", sa.Integer(), nullable=False, server_default=sa.text("2")),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date()),
        _created_at(),
    )

    op.create_table(
        "care_activities",  # LS-01..05
        _id(),
        sa.Column("programme_id", sa.Uuid(), sa.ForeignKey("care_programmes.id"), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("target", pg.JSONB(), nullable=False),
        sa.Column(
            "times_of_day",
            pg.ARRAY(sa.Time()),
            nullable=False,
            server_default=sa.text("'{}'::time[]"),
        ),
        _created_at(),
    )

    op.create_table(
        "vitals_config",  # VT-03: per-patient thresholds, clinician-set
        _id(),
        sa.Column("programme_id", sa.Uuid(), sa.ForeignKey("care_programmes.id"), nullable=False),
        sa.Column("vital", sa.Text(), nullable=False),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("plausible_min", sa.Numeric(), nullable=False),
        sa.Column("plausible_max", sa.Numeric(), nullable=False),
        sa.Column("set_by_user_id", sa.Uuid(), sa.ForeignKey("users.id")),
        _created_at(),
    )

    op.create_table(
        "symptoms_config",
        _id(),
        sa.Column("programme_id", sa.Uuid(), sa.ForeignKey("care_programmes.id"), nullable=False),
        sa.Column("symptom", sa.Text(), nullable=False),
        sa.Column("scale", sa.Text(), nullable=False),
        sa.Column("ask_order", sa.Integer(), nullable=False),
        _created_at(),
    )

    op.create_table(
        "appointments",
        _id(),
        sa.Column("programme_id", sa.Uuid(), sa.ForeignKey("care_programmes.id"), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("scheduled_for", TS, nullable=False),
        sa.Column("location", sa.Text()),
        sa.Column("preparation", sa.Text()),  # AP-01
        sa.Column("lead_time_hours", sa.Integer(), nullable=False, server_default=sa.text("24")),
        sa.Column(
            "state",
            _enum("appointment_state"),
            nullable=False,
            server_default=sa.text("'scheduled'"),
        ),
        _created_at(),
    )

    # -------------------------------------------------------- content library
    op.create_table(
        "content_items",  # KQ-01..05
        _id(),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        _created_at(),
        sa.UniqueConstraint("key", name="uq_content_items_key"),
    )

    op.create_table(
        "content_versions",  # immutable once published; a change = a new version
        _id(),
        sa.Column("content_id", sa.Uuid(), sa.ForeignKey("content_items.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("language", _enum("language_code"), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "variables",
            pg.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column("audio_uri", sa.Text()),
        sa.Column("approved_by", sa.Text(), nullable=False),
        sa.Column("approved_at", TS, nullable=False),
        _created_at(),
    )
    op.create_index(
        "content_versions_idx",
        "content_versions",
        ["content_id", "version", "language"],
        unique=True,
    )

    # --------------------------------------------------------- rules & alerts
    op.create_table(
        "rules",
        _id(),
        sa.Column("key", sa.Text(), nullable=False),
        _created_at(),
    )

    op.create_table(
        "rule_versions",
        _id(),
        sa.Column("rule_id", sa.Uuid(), sa.ForeignKey("rules.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("scope_kind", _enum("rule_scope_kind"), nullable=False),
        sa.Column("scope_ref", sa.Uuid()),
        sa.Column("condition", pg.JSONB(), nullable=False),
        sa.Column("severity", _enum("alert_severity"), nullable=False),
        sa.Column("sla_minutes", sa.Integer(), nullable=False),
        sa.Column("pathway", pg.ARRAY(sa.Text()), nullable=False),
        sa.Column("hot", sa.Boolean(), nullable=False, server_default=sa.text("false")),  # ES-03
        sa.Column("authored_by_user_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("effective_from", TS, nullable=False),
        _created_at(),
    )
    op.create_index("rule_versions_idx", "rule_versions", ["rule_id", "version"], unique=True)

    # --------------------------------------------------------------- calls
    op.create_table(
        "call_attempts",
        _id(),
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patients.id"), nullable=False),
        sa.Column("programme_id", sa.Uuid(), sa.ForeignKey("care_programmes.id"), nullable=False),
        sa.Column("direction", _enum("call_direction"), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("carrier_call_id", sa.Text()),
        sa.Column("disposition", _enum("call_disposition")),  # CM-07
        sa.Column("answered_by_patient", sa.Boolean()),  # CV-09
        sa.Column("language_used", _enum("language_code")),
        sa.Column("started_at", TS),
        sa.Column("ended_at", TS),
        sa.Column("recording_uri", sa.Text()),  # object-lock storage, CV-08
        sa.Column("transcript_uri", sa.Text()),
        sa.Column("resumed_from_node", sa.Text()),  # CM-05
        _created_at(),
    )
    op.create_index(
        "call_attempts_patient_idx",
        "call_attempts",
        ["patient_id", sa.text("created_at DESC")],
    )

    # MD-10: one row per SCHEDULED DOSE.
    op.create_table(
        "dose_events",
        _id(),
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patients.id"), nullable=False),
        sa.Column(
            "schedule_id", sa.Uuid(), sa.ForeignKey("medication_schedules.id"), nullable=False
        ),
        sa.Column("scheduled_for", TS, nullable=False),
        sa.Column(
            "state", _enum("dose_state"), nullable=False, server_default=sa.text("'pending'")
        ),
        sa.Column("confirmed_at", TS),
        sa.Column("deferral_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("reason", sa.Text()),  # MD-03
        sa.Column("call_id", sa.Uuid(), sa.ForeignKey("call_attempts.id")),
        _created_at(),
    )
    op.create_index("dose_events_patient_time_idx", "dose_events", ["patient_id", "scheduled_for"])

    op.create_table(
        "activity_events",
        _id(),
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patients.id"), nullable=False),
        sa.Column("activity_id", sa.Uuid(), sa.ForeignKey("care_activities.id"), nullable=False),
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("completed", sa.Boolean()),
        sa.Column(
            "capture",
            _enum("capture_state"),
            nullable=False,
            server_default=sa.text("'not_captured'"),
        ),
        sa.Column("detail", pg.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("call_id", sa.Uuid(), sa.ForeignKey("call_attempts.id")),
        _created_at(),
    )

    op.create_table(
        "vital_readings",
        _id(),
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patients.id"), nullable=False),
        sa.Column("vital", sa.Text(), nullable=False),
        # VT-05: three-state. Branch on `capture`, never on `value IS NULL`.
        sa.Column("capture", _enum("capture_state"), nullable=False),
        sa.Column("value", sa.Numeric()),
        sa.Column(
            "confirmed_by_readback",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("reported_at", TS, nullable=False),
        sa.Column("call_id", sa.Uuid(), sa.ForeignKey("call_attempts.id")),
        _created_at(),
    )
    op.create_index(
        "vital_readings_patient_idx",
        "vital_readings",
        ["patient_id", "vital", sa.text("reported_at DESC")],
    )

    # CI-04: structured classification AND verbatim text side by side.
    op.create_table(
        "symptom_reports",
        _id(),
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patients.id"), nullable=False),
        sa.Column("symptom", sa.Text(), nullable=False),
        sa.Column("is_configured", sa.Boolean(), nullable=False),
        sa.Column("capture", _enum("capture_state"), nullable=False),
        sa.Column("severity", sa.Integer()),
        sa.Column(
            "trend", _enum("symptom_trend"), nullable=False, server_default=sa.text("'unknown'")
        ),  # CI-03
        sa.Column("verbatim", sa.Text()),
        sa.Column("reported_on", sa.Date(), nullable=False),
        sa.Column("call_id", sa.Uuid(), sa.ForeignKey("call_attempts.id")),
        _created_at(),
    )
    op.create_index(
        "symptom_reports_patient_idx",
        "symptom_reports",
        ["patient_id", "symptom", sa.text("reported_on DESC")],
    )

    # Written DURING the call (CM-05), not at hang-up.
    op.create_table(
        "call_turns",
        _id(),
        sa.Column("call_id", sa.Uuid(), sa.ForeignKey("call_attempts.id"), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("node_id", sa.Text(), nullable=False),
        sa.Column("slot", sa.Text()),
        sa.Column("prompt_content_id", sa.Uuid()),  # loose ref, no FK
        sa.Column("prompt_content_version", sa.Integer()),  # KQ-04
        sa.Column("raw_asr", sa.Text()),
        sa.Column("normalised_value", pg.JSONB()),
        sa.Column("asr_confidence", sa.Numeric()),
        sa.Column("reask_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "capture",
            _enum("capture_state"),
            nullable=False,
            server_default=sa.text("'not_captured'"),
        ),
        sa.Column("occurred_at", TS, nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("call_turns_seq_idx", "call_turns", ["call_id", "sequence"], unique=True)

    op.create_table(
        "content_gaps",  # KQ-05
        _id(),
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patients.id")),
        sa.Column("call_id", sa.Uuid(), sa.ForeignKey("call_attempts.id")),
        sa.Column("question_verbatim", sa.Text(), nullable=False),
        sa.Column("language", _enum("language_code"), nullable=False),
        sa.Column("routed_to", sa.Text()),
        _created_at(),
    )

    op.create_table(
        "alerts",
        _id(),
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patients.id"), nullable=False),
        sa.Column(
            "rule_version_id", sa.Uuid(), sa.ForeignKey("rule_versions.id"), nullable=False
        ),
        sa.Column("severity", _enum("alert_severity"), nullable=False),
        sa.Column(
            "state", _enum("alert_state"), nullable=False, server_default=sa.text("'open'")
        ),
        sa.Column("fact_snapshot", pg.JSONB(), nullable=False),  # ES-05
        sa.Column("triggered_by_call_id", sa.Uuid(), sa.ForeignKey("call_attempts.id")),
        sa.Column("sla_due_at", TS, nullable=False),
        sa.Column("closed_by_user_id", sa.Uuid(), sa.ForeignKey("users.id")),  # ES-07
        sa.Column("closed_at", TS),
        _created_at(),
    )
    op.create_index(
        "alerts_open_idx",
        "alerts",
        ["patient_id", "state", "severity"],
        postgresql_where=sa.text("state <> 'closed'"),
    )

    op.create_table(
        "alert_events",
        _id(),
        sa.Column("alert_id", sa.Uuid(), sa.ForeignKey("alerts.id"), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("actor_caregiver_id", sa.Uuid(), sa.ForeignKey("caregivers.id")),
        sa.Column("note", sa.Text()),  # DB-04
        sa.Column("occurred_at", TS, nullable=False, server_default=sa.text("now()")),
    )

    op.create_table(
        "notifications",
        _id(),
        sa.Column("alert_id", sa.Uuid(), sa.ForeignKey("alerts.id")),
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patients.id"), nullable=False),
        sa.Column("recipient_caregiver_id", sa.Uuid(), sa.ForeignKey("caregivers.id")),
        sa.Column("recipient_user_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),  # ES-04 / GV-02: after category filtering
        sa.Column("sent_at", TS),
        sa.Column("delivered_at", TS),
        sa.Column("acknowledged_at", TS),
        _created_at(),
    )

    op.create_table(
        "care_progress_daily",  # PR-01
        _id(),
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patients.id"), nullable=False),
        sa.Column("on_date", sa.Date(), nullable=False),
        sa.Column("score", sa.Numeric(), nullable=False),
        sa.Column("components", pg.JSONB(), nullable=False),
        sa.Column("weights_used", pg.JSONB(), nullable=False),
        sa.Column("computed_at", TS, nullable=False, server_default=sa.text("now()")),
    )
    op.create_index(
        "care_progress_daily_idx", "care_progress_daily", ["patient_id", "on_date"], unique=True
    )

    # ---------------------------------------------------------------- audit
    # GV-03..05. RANGE-partitioned by month; append-only. Alembic can't express
    # PARTITION BY, so this one is raw DDL. No foreign keys by design.
    op.execute(
        """
        CREATE TABLE audit_log (
            id                 bigserial,
            occurred_at        timestamptz NOT NULL DEFAULT now(),
            actor_kind         text NOT NULL,
            actor_id           uuid,
            patient_id         uuid,
            event_type         text NOT NULL,
            subject_table      text,
            subject_id         uuid,
            before_value       jsonb,
            after_value        jsonb,
            content_version_id uuid,
            rule_version_id    uuid,
            PRIMARY KEY (id, occurred_at)
        ) PARTITION BY RANGE (occurred_at)
        """
    )
    op.execute("CREATE TABLE audit_log_default PARTITION OF audit_log DEFAULT")
    op.execute(
        "CREATE INDEX audit_log_patient_idx ON audit_log (patient_id, occurred_at DESC)"
    )

    # ------------------------------------------------ append-only enforcement
    # 1) Grants: the application role may read and append to audit_log, nothing more.
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                CREATE ROLE {APP_ROLE} LOGIN PASSWORD '{APP_ROLE}';
            END IF;
        END $$;
        """
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
    op.execute(
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}"
    )
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")
    op.execute(
        f"REVOKE UPDATE, DELETE, TRUNCATE ON audit_log, audit_log_default FROM {APP_ROLE}"
    )
    # Ordinary future tables inherit the baseline. A new audit-style table must
    # REVOKE explicitly in its own migration (see packages/care-api/README.md).
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_ROLE}"
    )
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT USAGE, SELECT ON SEQUENCES TO {APP_ROLE}"
    )

    # 2) Trigger: nobody rewrites audit history without first dropping this.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION audit_log_immutable() RETURNS trigger
            LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_log is append-only (% on %)', TG_OP, TG_TABLE_NAME
                USING ERRCODE = 'restrict_violation';
        END $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE TRIGGER audit_log_no_update
            BEFORE UPDATE OR DELETE ON audit_log
            FOR EACH ROW EXECUTE FUNCTION audit_log_immutable()
        """
    )


def downgrade() -> None:
    bind = op.get_bind()

    op.execute("DROP TRIGGER IF EXISTS audit_log_no_update ON audit_log")
    op.execute("DROP FUNCTION IF EXISTS audit_log_immutable()")

    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM {APP_ROLE}"
    )
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"REVOKE USAGE, SELECT ON SEQUENCES FROM {APP_ROLE}"
    )
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                EXECUTE 'REASSIGN OWNED BY {APP_ROLE} TO ' || quote_ident(current_user);
                DROP OWNED BY {APP_ROLE};
                DROP ROLE {APP_ROLE};
            END IF;
        END $$;
        """
    )

    op.execute("DROP TABLE IF EXISTS audit_log")  # cascades to audit_log_default

    for table in reversed(TABLES_IN_ORDER):
        op.drop_table(table)

    for name, _values in reversed(ENUMS):
        sa.Enum(name=name).drop(bind, checkfirst=True)
