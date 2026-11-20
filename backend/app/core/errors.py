"""Application errors and their Problem Details (RFC 9457) rendering."""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import request_id_var

ERROR_TYPE_BASE = "https://linkforge.local/errors/"

ErrorList = list[dict[str, Any]]


class AppError(Exception):
    """Base for every expected error: stable code, HTTP status, readable message."""

    def __init__(
        self, code: str, message: str, *, status: int, errors: ErrorList | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.errors = errors or []


class ValidationFailed(AppError):
    def __init__(self, code: str, message: str, *, errors: ErrorList | None = None):
        super().__init__(code, message, status=422, errors=errors)


class NotFound(AppError):
    def __init__(self, code: str, message: str, *, errors: ErrorList | None = None):
        super().__init__(code, message, status=404, errors=errors)


class Conflict(AppError):
    def __init__(self, code: str, message: str, *, errors: ErrorList | None = None):
        super().__init__(code, message, status=409, errors=errors)


class Unauthenticated(AppError):
    def __init__(self, code: str, message: str, *, errors: ErrorList | None = None):
        super().__init__(code, message, status=401, errors=errors)


class Forbidden(AppError):
    def __init__(self, code: str, message: str, *, errors: ErrorList | None = None):
        super().__init__(code, message, status=403, errors=errors)


class Gone(AppError):
    def __init__(self, code: str, message: str, *, errors: ErrorList | None = None):
        super().__init__(code, message, status=410, errors=errors)


class RateLimited(AppError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        retry_after_seconds: int,
        errors: ErrorList | None = None,
    ):
        super().__init__(code, message, status=429, errors=errors)
        self.retry_after_seconds = retry_after_seconds


def problem_response(
    status: int,
    code: str,
    detail: str,
    *,
    errors: ErrorList | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Build a Problem Details response carrying the current request id."""
    return JSONResponse(
        status_code=status,
        content={
            "type": f"{ERROR_TYPE_BASE}{code}",
            "title": code.replace("_", " ").capitalize(),
            "status": status,
            "code": code,
            "detail": detail,
            "errors": errors or [],
            "request_id": request_id_var.get(),
        },
        media_type="application/problem+json",
        headers=headers,
    )


def internal_error_response() -> JSONResponse:
    """Generic 500: no exception text, no traceback."""
    return problem_response(500, "internal_error", "An unexpected error occurred.")


_HTTP_CODES = {400: "bad_request", 404: "not_found", 405: "method_not_allowed"}


def register_error_handlers(app: FastAPI) -> None:
    """Map AppError, validation errors and framework HTTP errors to Problem Details.

    Unknown exceptions become a generic 500 in AccessLogMiddleware, which sits
    outside the framework's own error middleware (so the traceback is logged once).
    """

    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        headers = None
        if isinstance(exc, RateLimited):
            headers = {"Retry-After": str(exc.retry_after_seconds)}
        return problem_response(
            exc.status, exc.code, exc.message, errors=exc.errors, headers=headers
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {
                "field": ".".join(str(p) for p in (e["loc"][1:] or e["loc"])),
                "message": e["msg"],
            }
            for e in exc.errors()
        ]
        return problem_response(
            422, "validation_failed", "One or more fields are invalid.", errors=errors
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_CODES.get(exc.status_code, f"http_{exc.status_code}")
        detail = exc.detail if isinstance(exc.detail, str) else code.replace("_", " ")
        return problem_response(exc.status_code, code, detail, headers=exc.headers)
