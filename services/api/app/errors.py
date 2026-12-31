"""Domain errors and FastAPI exception handlers for services/api."""

from __future__ import annotations

import logging
import traceback
from http import HTTPStatus
from typing import TYPE_CHECKING

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.models.contracts import ErrorResponse, ValidationIssue
from app.models.jobs import ErrorCode

if TYPE_CHECKING:
    from fastapi import FastAPI, Request

logger = logging.getLogger(__name__)


class DomainError(Exception):
    """Base domain error mapped to a structured HTTP error response."""

    def __init__(self, code: str, status: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message


def _to_validation_issues(exc: RequestValidationError) -> list[ValidationIssue]:
    """Convert FastAPI validation errors into sanitized issues without raw input values."""
    issues: list[ValidationIssue] = []
    for err in exc.errors():
        raw_loc = err.get("loc", ())
        loc: list[str | int] = [
            part if isinstance(part, (str, int)) else str(part) for part in raw_loc
        ]
        issues.append(
            ValidationIssue(
                loc=loc,
                msg=str(err.get("msg", "Invalid value.")),
                type=str(err.get("type", "value_error")),
            )
        )
    return issues


def unexpected_error_response(exc: Exception) -> JSONResponse:
    """Log an unexpected exception without its message and return a fixed 500 response.

    Exception messages can quote request values, including approval tokens, so only the
    exception type and code locations are logged.
    """
    frames = traceback.extract_tb(exc.__traceback__)
    logger.error(
        "Unhandled %s while processing request at %s",
        type(exc).__name__,
        " > ".join(f"{frame.filename}:{frame.lineno}" for frame in frames),
    )
    body = ErrorResponse(code=ErrorCode.INTERNAL_ERROR, message="Internal server error.")
    return JSONResponse(status_code=500, content=body.model_dump(exclude_none=True))


def register_error_handlers(application: FastAPI) -> None:
    """Register structured handlers for domain, validation, and framework HTTP errors."""

    @application.exception_handler(DomainError)
    async def handle_domain_error(_request: Request, exc: DomainError) -> JSONResponse:
        body = ErrorResponse(code=exc.code, message=exc.message)
        return JSONResponse(
            status_code=exc.status,
            content=body.model_dump(exclude_none=True),
        )

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        # FastAPI decodes the body before it runs dependencies, so a malformed body would
        # otherwise answer an anonymous caller with 422 instead of 401.
        if request.url.path.startswith("/api/v1/"):
            try:
                request.app.state.access_guard.authenticate(request.headers)
            except DomainError as auth_error:
                return await handle_domain_error(request, auth_error)

        body = ErrorResponse(
            code=ErrorCode.VALIDATION_FAILED,
            message="Request validation failed.",
            issues=_to_validation_issues(exc),
        )
        return JSONResponse(
            status_code=422,
            content=body.model_dump(exclude_none=True),
        )

    @application.exception_handler(HTTPException)
    async def handle_http_exception(_request: Request, exc: HTTPException) -> JSONResponse:
        # Raised by the framework (unknown path, wrong method); domain code uses DomainError.
        status = HTTPStatus(exc.status_code)
        body = ErrorResponse(code=status.name, message=status.phrase)
        return JSONResponse(
            status_code=exc.status_code,
            content=body.model_dump(exclude_none=True),
            headers=exc.headers,
        )
