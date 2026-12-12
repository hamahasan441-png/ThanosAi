from __future__ import annotations

import logging
import math

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


class AppError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


def _request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", "unknown"))


def _validation_details(exc: RequestValidationError) -> list[dict[str, object]]:
    details: list[dict[str, object]] = []
    for item in exc.errors():
        details.append(
            {
                "loc": item.get("loc"),
                "msg": item.get("msg"),
                "type": item.get("type"),
            }
        )
    return details


def _retry_headers(exc: AppError) -> dict[str, str] | None:
    """A 429 or 503 that knows the wait says it in ``Retry-After`` (RFC 9110),
    so any HTTP client can back off without reading the body."""
    wait = (exc.details or {}).get("retry_after_s")
    if exc.status_code not in (429, 503) or isinstance(wait, bool) \
            or not isinstance(wait, (int, float)) or not 0 <= wait <= 86_400:
        return None
    return {"Retry-After": str(max(1, math.ceil(wait)))}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        logger.warning("application error %s", exc.code)
        error: dict[str, object] = {
            "code": exc.code,
            "message": exc.message,
            "request_id": _request_id(request),
        }
        if exc.details:
            error["details"] = exc.details
        return JSONResponse(status_code=exc.status_code, content={"error": error},
                            headers=_retry_headers(exc))

    @app.exception_handler(StarletteHTTPException)
    async def handle_http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed"
        code = "not_found" if exc.status_code == 404 else "http_error"
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": code,
                    "message": detail,
                    "request_id": _request_id(request),
                }
            },
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Request validation failed",
                    "details": _validation_details(exc),
                    "request_id": _request_id(request),
                }
            },
        )
