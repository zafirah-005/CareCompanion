"""Python mirrors of the PostgreSQL ENUM types declared in ``db/schema.sql``.

One :class:`enum.StrEnum` per PG enum. ``pg_enum`` wraps one as a SQLAlchemy
column type that emits the *values* (not the member names) and never tries to
``CREATE TYPE`` itself — the first migration owns type creation.
"""

from __future__ import annotations

import enum

import sqlalchemy as sa


class LanguageCode(enum.StrEnum):
    MARATHI = "mr"
    HINDI = "hi"
    ENGLISH = "en"


class ProgrammeStatus(enum.StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    WITHDRAWN = "withdrawn"


class ConsentPurpose(enum.StrEnum):
    VOICE_CONTACT = "voice_contact"
    CALL_RECORDING = "call_recording"
    DATA_PROCESSING = "data_processing"
    CAREGIVER_DISCLOSURE = "caregiver_disclosure"


class ConsentState(enum.StrEnum):
    GRANTED = "granted"
    WITHDRAWN = "withdrawn"


class DoseState(enum.StrEnum):
    PENDING = "pending"
    TAKEN = "taken"
    MISSED = "missed"
    DEFERRED = "deferred"


class CaptureState(enum.StrEnum):
    """VT-05 / CI-04: three-state. A missing value is never "normal"."""

    VALUE = "value"
    REFUSED = "refused"
    NOT_CAPTURED = "not_captured"


class SymptomTrend(enum.StrEnum):
    IMPROVED = "improved"
    UNCHANGED = "unchanged"
    WORSENED = "worsened"
    NEW = "new"
    UNKNOWN = "unknown"


class CallDirection(enum.StrEnum):
    OUTBOUND = "outbound"
    INBOUND = "inbound"


class CallDisposition(enum.StrEnum):
    COMPLETED = "completed"
    PARTIAL = "partial"
    NO_ANSWER = "no_answer"
    BUSY = "busy"
    UNREACHABLE = "unreachable"
    WRONG_PERSON = "wrong_person"
    DECLINED = "declined"
    DISCONNECTED = "disconnected"
    SKIPPED_DND = "skipped_dnd"
    SKIPPED_NO_CONSENT = "skipped_no_consent"
    SKIPPED_DEFERRED = "skipped_deferred"


class AlertSeverity(enum.StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    INFO = "info"


class AlertState(enum.StrEnum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    ACTIONED = "actioned"
    CLOSED = "closed"


class RuleScopeKind(enum.StrEnum):
    GLOBAL = "global"
    COHORT = "cohort"
    PATIENT = "patient"


class AppointmentState(enum.StrEnum):
    SCHEDULED = "scheduled"
    CONFIRMED = "confirmed"
    DECLINED = "declined"
    UNCERTAIN = "uncertain"
    ATTENDED = "attended"
    MISSED = "missed"
    RESCHEDULE_REQUESTED = "reschedule_requested"


class ContentApprovalState(enum.StrEnum):
    """A draft may still be edited or deleted; an approved row is permanently
    frozen (0002's trigger enforces this at the DB level, not just here)."""

    DRAFT = "draft"
    APPROVED = "approved"


# (python enum, PG type name) — the single source consumed by models and the
# first migration. Order is irrelevant; names must match db/schema.sql exactly.
PG_ENUMS: tuple[tuple[type[enum.StrEnum], str], ...] = (
    (LanguageCode, "language_code"),
    (ProgrammeStatus, "programme_status"),
    (ConsentPurpose, "consent_purpose"),
    (ConsentState, "consent_state"),
    (DoseState, "dose_state"),
    (CaptureState, "capture_state"),
    (SymptomTrend, "symptom_trend"),
    (CallDirection, "call_direction"),
    (CallDisposition, "call_disposition"),
    (AlertSeverity, "alert_severity"),
    (AlertState, "alert_state"),
    (RuleScopeKind, "rule_scope_kind"),
    (AppointmentState, "appointment_state"),
    (ContentApprovalState, "content_approval_state"),
)


def pg_enum(py_enum: type[enum.StrEnum], name: str) -> sa.Enum:
    """A SQLAlchemy ``Enum`` bound to an existing PG type, storing member values."""
    return sa.Enum(
        py_enum,
        name=name,
        values_callable=lambda enum_cls: [member.value for member in enum_cls],
        create_type=False,
        native_enum=True,
    )
