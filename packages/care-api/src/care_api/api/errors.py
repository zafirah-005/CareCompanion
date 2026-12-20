"""One exception handler for every care_api.services.errors.ServiceError."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from care_api.services.errors import ServiceError


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ServiceError)
    async def _handle_service_error(request: Request, exc: ServiceError) -> JSONResponse:
        del request  # unused, required by the exception_handler signature
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.to_detail()})
