"""Structured application errors and the global exception handlers.

Every error is rendered as ``{"error": {"code", "message", "details"}}``.
"""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("resolveai.errors")


class AppError(Exception):
    status_code = 500
    code = "internal_error"

    def __init__(self, message: str = "Something went wrong", details: Any = None):
        super().__init__(message)
        self.message = message
        self.details = details


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class UnauthorizedError(AppError):
    status_code = 401
    code = "unauthorized"


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class ValidationAppError(AppError):
    status_code = 422
    code = "validation_error"


class FileTooLargeError(AppError):
    status_code = 413
    code = "file_too_large"


class RateLimitError(AppError):
    status_code = 429
    code = "rate_limited"


class WorkflowStateError(AppError):
    status_code = 409
    code = "invalid_workflow_state"


class StorageUnavailableError(AppError):
    """The file-storage backend failed (disk, S3). Safe message; the cause is logged, never returned."""

    status_code = 503
    code = "storage_unavailable"


class ProviderConfigurationError(AppError):
    """A real provider was requested (MOCK_MODE=false) but is not configured."""

    status_code = 503
    code = "provider_not_configured"


class ProviderError(AppError):
    """An external provider failed. ``retryable`` tells the agent runner whether trying again could help.

    Messages are safe to show to users and to log: they never contain request bodies, API keys or response text.
    """

    status_code = 502
    code = "provider_error"
    retryable = True


class ProviderAuthError(ProviderError):
    """Credentials rejected (401/403). Retrying cannot help; the operator must fix the key."""

    code = "provider_auth_failed"
    retryable = False


class ProviderBadRequestError(ProviderError):
    """The provider rejected the request itself (400/404/422). A retry would fail the same way."""

    code = "provider_bad_request"
    retryable = False


class ProviderRateLimitError(ProviderError):
    """Quota or rate limit still exceeded after the SDK's own retries."""

    status_code = 503
    code = "provider_rate_limited"


class ProviderTimeoutError(ProviderError):
    code = "provider_timeout"


class ProviderOutputError(ProviderError):
    """The model answered but not in a usable form (truncated, not JSON, not matching the schema)."""

    code = "provider_invalid_output"


def _envelope(code: str, message: str, details: Any = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details}}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        if exc.status_code >= 500:
            logger.error("app_error code=%s message=%s", exc.code, exc.message)
        headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None
        return JSONResponse(
            status_code=exc.status_code,
            content=_envelope(exc.code, exc.message, exc.details),
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {"field": ".".join(str(p) for p in e["loc"] if p != "body"), "message": e["msg"]}
            for e in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content=_envelope("validation_error", "Request validation failed", details),
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_envelope("http_error", str(exc.detail)),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_exception type=%s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content=_envelope("internal_error", "An unexpected error occurred"),
        )


class BudgetExceededError(AppError):
    """A per-user or site-wide spending limit (AI cost, tokens or run count) has been reached."""

    status_code = 429
    code = "budget_exceeded"
