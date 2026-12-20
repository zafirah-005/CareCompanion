"""4.4: the pilot instrumentation report endpoint. Zero logic here, per the
existing router convention (see routers/dashboard.py) — resolves the query
window and calls the one service function.
"""

from __future__ import annotations

import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from care_api.api.deps import ActorContext, get_actor_context, get_session
from care_api.schemas.pilot_report import PilotReportRead
from care_api.services.pilot_report import build_pilot_report

router = APIRouter(tags=["reporting"])


@router.get("/reporting/pilot", response_model=PilotReportRead)
def get_pilot_report(
    start: datetime.datetime,
    end: datetime.datetime,
    session: Annotated[Session, Depends(get_session)],
    actor: Annotated[ActorContext, Depends(get_actor_context)],
) -> PilotReportRead:
    del actor  # RLS already scopes every query in build_pilot_report to the actor's facility
    return build_pilot_report(session, start=start, end=end)
