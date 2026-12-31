"""FastAPI entrypoint for services/doc with upload hygiene and singleton converter."""

from __future__ import annotations

import hashlib
import logging
import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile, status
from pydantic import BaseModel, ConfigDict

from app.config import DocSettings, get_doc_settings
from app.parsing import (
    SUPPORTED_EXTENSIONS,
    DoclingDocumentParser,
    DocumentParser,
    DocumentParsingError,
    build_chunker,
    build_document_converter,
)

_logger = logging.getLogger(__name__)


class ParsedChunk(BaseModel):
    """Structured text chunk returned by services/doc."""

    model_config = ConfigDict(frozen=True)

    node_id: str
    text: str


class ParseDocumentResponse(BaseModel):
    """Response payload for document parsing."""

    model_config = ConfigDict(frozen=True)

    filename: str
    sha256: str
    chunk_count: int
    chunks: list[ParsedChunk]


_cached_parser: DocumentParser | None = None


def get_parser(settings: Annotated[DocSettings, Depends(get_doc_settings)]) -> DocumentParser:
    """Return a lazily-initialized singleton Docling parser."""
    global _cached_parser
    if _cached_parser is None:
        converter = build_document_converter(settings)
        chunker = build_chunker(settings)
        _cached_parser = DoclingDocumentParser(converter=converter, chunker=chunker)
    return _cached_parser


def create_app() -> FastAPI:
    """Create and configure the document service FastAPI app."""
    application = FastAPI(
        title="agentic-doc-starter Document Service",
        version="0.1.0",
        description="Docling parsing, OCR pinning, and provenance-preserving chunking.",
    )

    @application.get("/health")
    def health() -> dict[str, str]:
        """Liveness probe."""
        return {"status": "ok"}

    @application.post("/api/v1/parse", response_model=ParseDocumentResponse)
    async def parse_upload(
        file: Annotated[UploadFile, File()],
        settings: Annotated[DocSettings, Depends(get_doc_settings)],
        parser: Annotated[DocumentParser, Depends(get_parser)],
    ) -> ParseDocumentResponse:
        """Validate extension & size, stage safely, and parse with Docling."""
        safe_name = Path(file.filename or "upload.bin").name
        suffix = Path(safe_name).suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"Unsupported file extension '{suffix}'.",
            )

        raw_bytes = await file.read(settings.doc_max_upload_bytes + 1)
        if len(raw_bytes) > settings.doc_max_upload_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="Uploaded file exceeds configured size limit.",
            )

        digest = hashlib.sha256(raw_bytes).hexdigest()
        with tempfile.TemporaryDirectory(prefix="starter-doc-") as tmp_dir:
            staged_path = Path(tmp_dir) / f"document{suffix}"
            staged_path.write_bytes(raw_bytes)
            try:
                nodes = parser.parse(staged_path)
            except DocumentParsingError as exc:
                # The exception text can contain the staged temp path; log its type only.
                _logger.warning("document parse failed: %s", type(exc.__cause__ or exc).__name__)
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="DOCUMENT_PARSE_FAILED",
                ) from exc

        chunks = [ParsedChunk(node_id=node.node_id, text=node.get_content()) for node in nodes]
        return ParseDocumentResponse(
            filename=safe_name,
            sha256=digest,
            chunk_count=len(chunks),
            chunks=chunks,
        )

    return application


app = create_app()
