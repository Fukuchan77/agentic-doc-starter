"""Runtime primitives for per-app parser reuse and bounded parse concurrency."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

import anyio
import anyio.to_thread

from app.errors import ParserOverloaded
from app.parsing import (
    DoclingDocumentParser,
    DocumentParser,
    build_chunker,
    build_document_converter,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from app.config import DocSettings

DEFAULT_ACQUIRE_TIMEOUT_SECONDS = 30.0


def _build_default_parser(settings: DocSettings) -> DocumentParser:
    """Construct the default Docling parser with pinned OCR and HybridChunker."""
    converter = build_document_converter(settings)
    chunker = build_chunker(settings)
    return DoclingDocumentParser(converter=converter, chunker=chunker)


class ParserProvider:
    """Lazily constructs and caches a single DocumentParser per FastAPI app instance."""

    def __init__(
        self,
        settings: DocSettings,
        parser_factory: Callable[[DocSettings], DocumentParser] | None = None,
    ) -> None:
        self._settings = settings
        self._factory = parser_factory or _build_default_parser
        self._lock = threading.Lock()
        self._parser: DocumentParser | None = None

    def get(self) -> DocumentParser:
        """Return the cached parser, constructing it at most once under a lock."""
        if self._parser is None:
            with self._lock:
                if self._parser is None:
                    self._parser = self._factory(self._settings)
        return self._parser


class ParseLimiter:
    """Limits concurrent synchronous document parsing with a bounded wait timeout."""

    def __init__(
        self,
        max_concurrency: int,
        acquire_timeout_seconds: float = DEFAULT_ACQUIRE_TIMEOUT_SECONDS,
    ) -> None:
        if max_concurrency < 1:
            msg = "max_concurrency must be at least 1"
            raise ValueError(msg)
        if acquire_timeout_seconds <= 0:
            msg = "acquire_timeout_seconds must be positive"
            raise ValueError(msg)
        self._limiter = anyio.CapacityLimiter(max_concurrency)
        self._acquire_timeout_seconds = acquire_timeout_seconds

    async def run[T](self, func: Callable[[], T]) -> T:
        """Acquire a concurrency slot (timing out to 503) and run ``func`` in a worker thread."""
        try:
            with anyio.fail_after(self._acquire_timeout_seconds):
                await self._limiter.acquire()
        except TimeoutError as exc:
            raise ParserOverloaded from exc

        try:
            return await anyio.to_thread.run_sync(func)
        finally:
            self._limiter.release()
