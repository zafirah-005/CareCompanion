"""Shared Pydantic v2 base.

``*Create`` models carry what a caller supplies; ``*Read`` models mirror a full
stored row and are built straight from ORM instances (``from_attributes=True``).
Clinical *records* are English; patient-facing *content* is localised elsewhere.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict

# E.164: a leading '+', a non-zero first digit, up to 15 digits total.
# Public: services.activation reuses this to re-check a stored value (ON-06).
E164_PATTERN = re.compile(r"^\+[1-9]\d{6,14}$")


class ORMModel(BaseModel):
    """Read model base: validates from ORM objects and forbids unknown fields."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class InputModel(BaseModel):
    """Create/update payload base: reject unknown fields rather than silently drop them."""

    model_config = ConfigDict(extra="forbid")


def validate_e164(value: str) -> str:
    """Shared phone-number check (ON-01): must be a well-formed E.164 number.

    The database only enforces ``NOT NULL`` on ``phone_e164`` — an empty or
    malformed string still satisfies that. This is the real format check, applied
    to every payload that carries a phone number before it reaches the database.
    """
    if not E164_PATTERN.match(value):
        raise ValueError(f"{value!r} is not a valid E.164 phone number")
    return value
