"""FastAPI entrypoint for services/doc with upload hygiene and bounded concurrency."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated, cast

from fastapi import Depends, FastAPI, File, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from app.config import DocSettings, get_doc_settings
from app.errors import (
    DocumentParseFailed,
    ErrorResponse,
    UploadTooLarge,
    install_error_handlers,
)
from app.parsing import DocumentParser, DocumentParsingError, ParsedChunk, ParsedDocument
from app.runtime import DEFAULT_ACQUIRE_TIMEOUT_SECONDS, ParseLimiter, ParserProvider
from app.uploads import (
    MULTIPART_OVERHEAD_BYTES,
    check_content_matches,
    check_extension,
    read_bounded,
    sanitize_filename,
    staged_file,
)

_logger = logging.getLogger(__name__)


class ParseDocumentResponse(BaseModel):
    """Response payload for document parsing."""

    model_config = ConfigDict(frozen=True)

    filename: str
    sha256: str
    chunk_count: int
    chunks: list[ParsedChunk]


@dataclass(frozen=True, slots=True)
class DocAppOverrides:
    """Optional dependency overrides for constructing an isolated document service app."""

    settings: DocSettings | None = None
    parser: DocumentParser | None = None
    parser_factory: Callable[[DocSettings], DocumentParser] | None = None
    parse_limiter: ParseLimiter | None = None
    acquire_timeout_seconds: float | None = None


def get_settings(request: Request) -> DocSettings:
    """Return the document service settings attached to the current app."""
    return cast("DocSettings", request.app.state.settings)


def get_parser_provider(request: Request) -> ParserProvider:
    """Return the per-app singleton document parser provider."""
    return cast("ParserProvider", request.app.state.parser_provider)


def get_parse_limiter(request: Request) -> ParseLimiter:
    """Return the per-app concurrency limiter."""
    return cast("ParseLimiter", request.app.state.parse_limiter)


def _resolve_parser_provider(
    settings: DocSettings,
    overrides: DocAppOverrides | None,
) -> ParserProvider:
    if overrides is not None and overrides.parser is not None:
        fixed_parser = overrides.parser
        return ParserProvider(settings=settings, parser_factory=lambda _s: fixed_parser)
    factory = overrides.parser_factory if overrides is not None else None
    return ParserProvider(settings=settings, parser_factory=factory)


def _resolve_parse_limiter(
    settings: DocSettings,
    overrides: DocAppOverrides | None,
) -> ParseLimiter:
    if overrides is not None and overrides.parse_limiter is not None:
        return overrides.parse_limiter
    timeout = (
        overrides.acquire_timeout_seconds
        if overrides is not None and overrides.acquire_timeout_seconds is not None
        else DEFAULT_ACQUIRE_TIMEOUT_SECONDS
    )
    return ParseLimiter(
        max_concurrency=settings.doc_max_concurrency,
        acquire_timeout_seconds=timeout,
    )


def create_app(overrides: DocAppOverrides | None = None) -> FastAPI:
    """Create and configure the document service FastAPI application."""
    settings = (
        overrides.settings
        if overrides is not None and overrides.settings is not None
        else get_doc_settings()
    )

    application = FastAPI(
        title="agentic-doc-starter Document Service",
        version="0.1.0",
        description="Docling parsing, OCR pinning, and provenance-preserving chunking.",
        responses={
            413: {"model": ErrorResponse},
            415: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            500: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
    )
    application.state.settings = settings
    application.state.parser_provider = _resolve_parser_provider(settings, overrides)
    application.state.parse_limiter = _resolve_parse_limiter(settings, overrides)

    @application.middleware("http")
    async def reject_declared_oversize(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        # Refused before the multipart parser spools the body to disk. A request without
        # Content-Length is still bounded by read_bounded, after it has been received.
        declared = request.headers.get("content-length", "")
        limit = settings.doc_max_upload_bytes + MULTIPART_OVERHEAD_BYTES
        if declared.isdecimal() and int(declared) > limit:
            error = UploadTooLarge()
            body = ErrorResponse(code=error.code, message=error.message)
            return JSONResponse(
                status_code=error.status, content=body.model_dump(exclude_none=True)
            )
        return await call_next(request)

    # Registered after the size check so that it wraps it and adds no-store to the 413.
    install_error_handlers(application)

    @application.get("/health")
    def health() -> dict[str, str]:
        """Liveness probe."""
        return {"status": "ok"}

    @application.post("/api/v1/parse", response_model=ParseDocumentResponse)
    async def parse_upload(
        file: Annotated[UploadFile, File()],
        app_settings: Annotated[DocSettings, Depends(get_settings)],
        provider: Annotated[ParserProvider, Depends(get_parser_provider)],
        limiter: Annotated[ParseLimiter, Depends(get_parse_limiter)],
    ) -> ParseDocumentResponse:
        """Validate extension, size, and content, stage safely, and parse with bounded concurrency."""
        extension = check_extension(file.filename)
        safe_name = sanitize_filename(file.filename)
        raw_bytes = await read_bounded(file, app_settings.doc_max_upload_bytes)
        check_content_matches(extension, raw_bytes)

        digest = hashlib.sha256(raw_bytes).hexdigest()

        def _stage_and_parse() -> ParsedDocument:
            parser = provider.get()
            with staged_file(raw_bytes, extension) as staged_path:
                # Only parse() blames the document. A parser that cannot be built or a file
                # that cannot be staged is a server fault and stays a 500.
                try:
                    return parser.parse(staged_path)
                except DocumentParsingError:
                    raise
                except Exception as exc:
                    msg = "Parser raised an unexpected error."
                    raise DocumentParsingError(msg) from exc

        try:
            parsed = await limiter.run(_stage_and_parse)
        except DocumentParsingError as exc:
            # The exception text can contain the staged temp path; log its type only.
            _logger.warning("document parse failed: %s", type(exc.__cause__ or exc).__name__)
            raise DocumentParseFailed from exc

        return ParseDocumentResponse(
            filename=safe_name,
            sha256=digest,
            chunk_count=len(parsed.chunks),
            chunks=parsed.chunks,
        )

    return application


app = create_app()
