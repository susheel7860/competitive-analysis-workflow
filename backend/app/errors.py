"""Error envelope and stable error codes.

All API errors look like: {"error": {"code": "...", "message": "...", "details": {...}}}
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class ErrorCode:
    VALIDATION_ERROR = "VALIDATION_ERROR"
    UNAUTHORIZED = "UNAUTHORIZED"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    REPORT_NOT_READY = "REPORT_NOT_READY"
    # analysis failures
    WORKFLOW_TRIGGER_FAILED = "WORKFLOW_TRIGGER_FAILED"
    WORKFLOW_FAILED = "WORKFLOW_FAILED"
    RESEARCH_FAILED = "RESEARCH_FAILED"
    LLM_UNAVAILABLE = "LLM_UNAVAILABLE"
    LLM_INVALID_OUTPUT = "LLM_INVALID_OUTPUT"
    TIMEOUT = "TIMEOUT"
    # email failures
    NO_EMAIL_CONNECTION = "NO_EMAIL_CONNECTION"
    EMAIL_AUTH_FAILED = "EMAIL_AUTH_FAILED"
    EMAIL_REJECTED = "EMAIL_REJECTED"
    EMAIL_PROVIDER_UNAVAILABLE = "EMAIL_PROVIDER_UNAVAILABLE"
    OAUTH_FAILED = "OAUTH_FAILED"
    CONFIG_ERROR = "CONFIG_ERROR"


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status_code, self.code, self.message, self.details = status_code, code, message, details or {}


def not_found(what: str = "Resource") -> ApiError:
    # 404 (not 403) for resources owned by someone else: never reveal existence.
    return ApiError(404, ErrorCode.NOT_FOUND, f"{what} not found")


def _envelope(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "details": details or {}}}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=_envelope(exc.code, exc.message, exc.details))

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"loc": list(e.get("loc", [])), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()
        ]
        return JSONResponse(
            status_code=422, content=_envelope(ErrorCode.VALIDATION_ERROR, "Request validation failed", {"errors": errors})
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {401: ErrorCode.UNAUTHORIZED, 404: ErrorCode.NOT_FOUND}.get(exc.status_code, "HTTP_ERROR")
        return JSONResponse(status_code=exc.status_code, content=_envelope(code, str(exc.detail)))
