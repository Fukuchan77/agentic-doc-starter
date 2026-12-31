"""Domain errors and FastAPI exception handlers for services/api."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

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


def register_error_handlers(application: FastAPI) -> None:
    """Register structured handlers for domain, validation, and unexpected errors."""

    @application.exception_handler(DomainError)
    async def handle_domain_error(_request: Request, exc: DomainError) -> JSONResponse:
        body = ErrorResponse(code=exc.code, message=exc.message)
        return JSONResponse(
            status_code=exc.status,
            content=body.model_dump(exclude_none=True),
        )

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        body = ErrorResponse(
            code=ErrorCode.VALIDATION_FAILED,
            message="Request validation failed.",
            issues=_to_validation_issues(exc),
        )
        return JSONResponse(
            status_code=422,
            content=body.model_dump(exclude_none=True),
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled exception while processing request", exc_info=exc)
        body = ErrorResponse(
            code=ErrorCode.INTERNAL_ERROR,
            message="Internal server error.",
        )
        # ServerErrorMiddleware sits outside user HTTP middleware, so set no-store directly.
        return JSONResponse(
            status_code=500,
            content=body.model_dump(exclude_none=True),
            headers={"Cache-Control": "no-store"},
        )
