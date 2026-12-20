"""FastAPI app factory for care-api.

Run locally with ``uvicorn care_api.api.app:create_app --factory --reload``
(from ``packages/care-api``, with ``DATABASE_URL`` set to the ``care_app`` role).
"""

from __future__ import annotations

from fastapi import FastAPI

from care_api.api.errors import register_exception_handlers
from care_api.api.routers import (
    activation,
    alerts,
    call_schedule,
    calls,
    care_plan,
    caregivers,
    consents,
    dashboard,
    facilities,
    patients,
    pilot_report,
    rules,
    users,
)


def create_app() -> FastAPI:
    app = FastAPI(title="care-api", version="0.1.0")
    register_exception_handlers(app)

    app.include_router(facilities.router)
    app.include_router(patients.router)
    app.include_router(calls.router)
    app.include_router(call_schedule.router)
    app.include_router(care_plan.router)
    app.include_router(caregivers.router)
    app.include_router(consents.router)
    app.include_router(activation.router)
    app.include_router(rules.router)
    app.include_router(alerts.router)
    app.include_router(dashboard.router)
    app.include_router(users.router)
    app.include_router(pilot_report.router)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app
