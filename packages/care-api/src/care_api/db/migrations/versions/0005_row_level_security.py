"""row-level security: facility isolation (DB-05)

Phase 4 turns the header-based "acting user" into a real security control: the
new ``get_actor_context`` dependency (api/deps.py) resolves the caller against
a ``users`` row and calls ``set_config('app.current_facility_id', ...)`` for
the duration of the request's transaction. This migration is the other half —
without an RLS policy, a facility-blind ``care_app`` role could still read or
write any facility's rows regardless of what the application layer intended.

Design, matching the plan agreed for this feature:

* ``patients`` gets a direct ``facility_id`` predicate.
* Every table with a ``patient_id`` FK gets a one-hop predicate
  (``patient_id IN (SELECT id FROM patients WHERE facility_id = ...)``).
* Tables one join further from ``patients`` (``appointments``, ``medications``,
  ``medication_schedules``, ``call_turns``, ``alert_events``) get their OWN
  policy, subquerying all the way through to ``patients`` rather than trusting
  the parent table's policy alone — defense in depth: a future endpoint that
  queries e.g. ``alert_events`` directly, without joining ``alerts``, still
  can't leak across facilities.
* Every predicate uses ``current_setting(..., true)`` (the ``missing_ok``
  form): a session that never sets ``app.current_facility_id`` sees the
  setting as NULL, every comparison against it is NULL (not true), and RLS
  therefore hides every row — fails closed, never open.
* No RLS on ``facilities``/``users`` (the auth bootstrap has to read them
  before any facility context exists) or on ``rules``/``rule_versions``/
  ``content_*``/``notifications``/``symptoms_config``/``vitals_config``/
  ``care_progress_daily``/``audit_log`` — out of this feature's scope (DB-05
  only asks for patient-data isolation); flag the notifications/
  care_progress_daily gap for a follow-up if a later phase surfaces them
  directly in the dashboard.

Also creates ``care_system``: a second application role, identical to
``care_app`` (same grants/revokes, mirroring migration 0001's block exactly)
except ``BYPASSRLS``. `scheduler` (sweeps every active patient across every
facility to evaluate rules) and `voice-runner` (places/records calls for
whichever patient it's currently handling, not scoped to one facility) have no
single "acting user" a request-scoped RLS session could be built around — they
are legitimately cross-facility system processes, not care-api's per-request
API path. ``care_app`` stays exactly as facility-scoped as before; this is a
second, narrower-purpose role, not a way around RLS for care-api itself.

Revision ID: 0005
Revises: 0004
Create Date: 2026-09-14
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The one predicate every policy ultimately bottoms out on.
_FACILITY_PREDICATE = "facility_id = current_setting('app.current_facility_id', true)::uuid"

# ``patients`` itself, plus every table that hangs directly off it via a
# ``patient_id`` FK (one join hop from `patients`).
_PATIENT_SCOPED_TABLES: tuple[str, ...] = (
    "alerts",
    "call_attempts",
    "symptom_reports",
    "vital_readings",
    "dose_events",
    "activity_events",
    "care_programmes",
    "caregivers",
    "consents",
)

_ONE_HOP_PREDICATE = f"patient_id IN (SELECT id FROM patients WHERE {_FACILITY_PREDICATE})"

# One join further out — each gets its own policy rather than relying on the
# parent table's (defense in depth, see module docstring).
_TWO_HOP_POLICIES: dict[str, str] = {
    "appointments": (
        "programme_id IN ("
        "SELECT cp.id FROM care_programmes cp "
        "JOIN patients p ON p.id = cp.patient_id "
        f"WHERE p.{_FACILITY_PREDICATE})"
    ),
    "medications": (
        "programme_id IN ("
        "SELECT cp.id FROM care_programmes cp "
        "JOIN patients p ON p.id = cp.patient_id "
        f"WHERE p.{_FACILITY_PREDICATE})"
    ),
    "medication_schedules": (
        "medication_id IN ("
        "SELECT m.id FROM medications m "
        "JOIN care_programmes cp ON cp.id = m.programme_id "
        "JOIN patients p ON p.id = cp.patient_id "
        f"WHERE p.{_FACILITY_PREDICATE})"
    ),
    "call_turns": (
        "call_id IN ("
        "SELECT ca.id FROM call_attempts ca "
        "JOIN patients p ON p.id = ca.patient_id "
        f"WHERE p.{_FACILITY_PREDICATE})"
    ),
    "alert_events": (
        "alert_id IN ("
        "SELECT a.id FROM alerts a "
        "JOIN patients p ON p.id = a.patient_id "
        f"WHERE p.{_FACILITY_PREDICATE})"
    ),
}

# Every table this migration touches, in a fixed order so upgrade/downgrade
# are each other's mirror image.
_ALL_RLS_TABLES: tuple[str, ...] = (
    "patients",
    *_PATIENT_SCOPED_TABLES,
    *_TWO_HOP_POLICIES.keys(),
)


def _policy_name(table: str) -> str:
    return f"{table}_facility_isolation"


def _enable_with_policy(table: str, predicate: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {_policy_name(table)} ON {table} "
        f"FOR ALL USING ({predicate}) WITH CHECK ({predicate})"
    )


# Mirrors migration 0001's APP_ROLE ("care_app") block exactly — same LOGIN
# password convention, same grants, same audit_log append-only revoke — except
# BYPASSRLS, since this role's whole purpose is legitimate cross-facility access.
SYSTEM_ROLE = "care_system"


def _create_system_role() -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{SYSTEM_ROLE}') THEN
                CREATE ROLE {SYSTEM_ROLE} LOGIN PASSWORD '{SYSTEM_ROLE}' BYPASSRLS;
            END IF;
        END $$;
        """
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {SYSTEM_ROLE}")
    op.execute(
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {SYSTEM_ROLE}"
    )
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {SYSTEM_ROLE}")
    op.execute(
        f"REVOKE UPDATE, DELETE, TRUNCATE ON audit_log, audit_log_default FROM {SYSTEM_ROLE}"
    )
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {SYSTEM_ROLE}"
    )
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT USAGE, SELECT ON SEQUENCES TO {SYSTEM_ROLE}"
    )


def _drop_system_role() -> None:
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM {SYSTEM_ROLE}"
    )
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"REVOKE USAGE, SELECT ON SEQUENCES FROM {SYSTEM_ROLE}"
    )
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{SYSTEM_ROLE}') THEN
                EXECUTE 'REASSIGN OWNED BY {SYSTEM_ROLE} TO ' || quote_ident(current_user);
                DROP OWNED BY {SYSTEM_ROLE};
                DROP ROLE {SYSTEM_ROLE};
            END IF;
        END $$;
        """
    )


def upgrade() -> None:
    _enable_with_policy("patients", _FACILITY_PREDICATE)

    for table in _PATIENT_SCOPED_TABLES:
        _enable_with_policy(table, _ONE_HOP_PREDICATE)

    for table, predicate in _TWO_HOP_POLICIES.items():
        _enable_with_policy(table, predicate)

    _create_system_role()


def downgrade() -> None:
    _drop_system_role()

    for table in reversed(_ALL_RLS_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {_policy_name(table)} ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
