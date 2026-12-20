"""Starting a call to a patient from the dashboard, and reading how it went."""

from __future__ import annotations

import datetime
import uuid

from care_api.db.enums import CaptureState, LanguageCode
from care_api.schemas.common import ORMModel


class CallAnswerRead(ORMModel):
    """One answer the patient gave on the call, as saved when they said it.

    ``severity`` is only set when ``capture`` is ``value``: a refused or
    un-heard answer is never shown as a number."""

    symptom: str
    capture: CaptureState
    severity: int | None


class CallStatusRead(ORMModel):
    call_id: uuid.UUID
    patient_id: uuid.UUID
    #: calling | completed | partial | no_answer | unreachable | ... A call is
    #: ``calling`` from the moment it is dialled until it has ended.
    status: str
    started_at: datetime.datetime | None
    ended_at: datetime.datetime | None
    answers: list[CallAnswerRead]


class RecentCallRead(ORMModel):
    """One row of the patient page's "Recent calls": a call as saved in the database."""

    call_id: uuid.UUID
    #: When the call was placed: ``started_at`` once it has started, else when it was dialled.
    placed_at: datetime.datetime
    ended_at: datetime.datetime | None
    #: Same vocabulary as ``CallStatusRead.status``: ``calling`` until it has ended,
    #: then its disposition (completed, partial, disconnected, ...).
    status: str
    language: LanguageCode | None
    answers: list[CallAnswerRead]
