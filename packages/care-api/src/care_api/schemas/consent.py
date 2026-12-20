"""Consent schemas — ON-04, PL-03, PL-04.

One payload per purpose. Withdrawing one purpose is a separate write with its own
``state`` transition; nothing here bundles purposes together.
"""

from __future__ import annotations

import datetime
import uuid

from care_api.db.enums import ConsentPurpose, ConsentState, LanguageCode
from care_api.schemas.common import InputModel, ORMModel


class ConsentCreate(InputModel):
    patient_id: uuid.UUID
    purpose: ConsentPurpose
    state: ConsentState
    # DPDP: keep the exact notice text/language shown at capture.
    notice_version: str
    notice_language: LanguageCode
    granted_at: datetime.datetime | None = None
    withdrawn_at: datetime.datetime | None = None
    captured_by_user_id: uuid.UUID | None = None


class ConsentRead(ORMModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    purpose: ConsentPurpose
    state: ConsentState
    notice_version: str
    notice_language: LanguageCode
    granted_at: datetime.datetime | None
    withdrawn_at: datetime.datetime | None
    captured_by_user_id: uuid.UUID | None
    created_at: datetime.datetime
