"""Domain errors, structured HTTP error handlers, and no-store middleware for services/doc."""

from __future__ import annotations

import logging
import traceback
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from fastapi import FastAPI, Request, Response

_logger = logging.getLogger(__name__)


class ValidationIssue(BaseModel):
    """Sanitized validation issue without raw input values."""

    model_config = ConfigDict(frozen=True)

    loc: list[str | int]
    msg: str
    type: str


class ErrorResponse(BaseModel):
    """Structured error envelope returned by the document service."""

    model_config = ConfigDict(frozen=True)

    code: str
    message: str
    issues: list[ValidationIssue] | None = None


class DomainError(Exception):
    """Base error mapped to a structured HTTP error response."""

    def __init__(self, code: str, status: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message


class UnsupportedFileType(DomainError):  # noqa: N818 - public contract name
    """Raised when an uploaded file has an extension outside the allowlist."""

    def __init__(self, message: str = "Unsupported file type.") -> None:
        super().__init__(code="UNSUPPORTED_FILE_TYPE", status=415, message=message)


class ContentTypeMismatch(DomainError):  # noqa: N818 - public contract name
    """Raised when uploaded file bytes do not match the declared extension."""

    def __init__(
        self,
        message: str = "Uploaded file content does not match its extension.",
    ) -> None:
        super().__init__(code="CONTENT_TYPE_MISMATCH", status=415, message=message)


class UploadTooLarge(DomainError):  # noqa: N818 - public contract name
    """Raised when an uploaded file exceeds the configured byte limit."""

    def __init__(self, message: str = "Uploaded file exceeds configured size limit.") -> None:
        super().__init__(code="FILE_TOO_LARGE", status=413, message=message)


class DocumentParseFailed(DomainError):  # noqa: N818 - public contract name
    """Raised when document parsing fails; returns a fixed, path-free message."""

    def __init__(self, message: str = "Document parsing failed.") -> None:
        super().__init__(code="DOCUMENT_PARSE_FAILED", status=422, message=message)


class ParserOverloaded(DomainError):  # noqa: N818 - public contract name
    """Raised when waiting for a parse concurrency slot times out."""

    def __init__(self, message: str = "Document parser is busy; retry later.") -> None:
        super().__init__(code="SERVICE_UNAVAILABLE", status=503, message=message)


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
    """Log an unexpected exception without its message and return a fixed 500 response."""
    frames = traceback.extract_tb(exc.__traceback__)
    _logger.error(
        "Unhandled %s while processing request at %s",
        type(exc).__name__,
        " > ".join(f"{Path(frame.filename).name}:{frame.lineno}" for frame in frames),
    )
    body = ErrorResponse(code="INTERNAL_ERROR", message="Internal server error.")
    return JSONResponse(status_code=500, content=body.model_dump(exclude_none=True))


def install_error_handlers(application: FastAPI) -> None:
    """Register no-store middleware and structured HTTP exception handlers."""

    @application.middleware("http")
    async def add_no_store_and_catch_unexpected(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        # Catch unexpected exceptions here rather than in an exception handler so Starlette
        # does not re-raise and log raw exception messages containing temporary paths.
        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001 - last-resort boundary
            response = unexpected_error_response(exc)
        response.headers["Cache-Control"] = "no-store"
        return response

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
            code="VALIDATION_FAILED",
            message="Request validation failed.",
            issues=_to_validation_issues(exc),
        )
        return JSONResponse(
            status_code=422,
            content=body.model_dump(exclude_none=True),
        )

    @application.exception_handler(HTTPException)
    async def handle_http_exception(_request: Request, exc: HTTPException) -> JSONResponse:
        http_status = HTTPStatus(exc.status_code)
        body = ErrorResponse(code=http_status.name, message=http_status.phrase)
        return JSONResponse(
            status_code=exc.status_code,
            content=body.model_dump(exclude_none=True),
            headers=exc.headers,
        )
