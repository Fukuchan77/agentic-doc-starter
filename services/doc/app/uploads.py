"""Upload validation, content sniffing, bounded reads, and safe temporary staging."""

from __future__ import annotations

import io
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol

from app.errors import ContentTypeMismatch, UnsupportedFileType, UploadTooLarge

if TYPE_CHECKING:
    from collections.abc import Generator

SupportedExtension = Literal[".pdf", ".pptx", ".xlsx"]

_EXTENSION_MAP: dict[str, SupportedExtension] = {
    ".pdf": ".pdf",
    ".pptx": ".pptx",
    ".xlsx": ".xlsx",
}

_OOXML_MAIN_PART: dict[Literal[".pptx", ".xlsx"], str] = {
    ".pptx": "ppt/presentation.xml",
    ".xlsx": "xl/workbook.xml",
}

_PDF_MAGIC = b"%PDF-"
_CONTENT_TYPES_ENTRY = "[Content_Types].xml"
MAX_FILENAME_LENGTH = 255
DEFAULT_FILENAME = "upload.bin"
# Room for the multipart boundaries and part headers around a file of the maximum size.
MULTIPART_OVERHEAD_BYTES = 64 * 1024


class AsyncReadable(Protocol):
    """Minimal async reader protocol satisfied by FastAPI UploadFile."""

    async def read(self, size: int = -1) -> bytes:
        """Read up to ``size`` bytes asynchronously."""
        ...


def sanitize_filename(filename: str | None) -> str:
    """Return a display-safe basename truncated to 255 characters.

    Never use the returned value as a filesystem path.
    """
    raw_name = Path(filename or "").name
    if not raw_name or raw_name in {".", ".."}:
        return DEFAULT_FILENAME
    return raw_name[:MAX_FILENAME_LENGTH]


def check_extension(filename: str | None) -> SupportedExtension:
    """Validate and normalize the file extension against the allowlist."""
    if not filename:
        raise UnsupportedFileType
    suffix = Path(filename).suffix.lower()
    matched = _EXTENSION_MAP.get(suffix)
    if matched is None:
        raise UnsupportedFileType
    return matched


def check_content_matches(extension: SupportedExtension, data: bytes) -> None:
    """Verify that uploaded bytes match the declared extension without decompressing ZIPs."""
    if extension == ".pdf":
        if not data.startswith(_PDF_MAGIC):
            raise ContentTypeMismatch
        return

    required_part = _OOXML_MAIN_PART[extension]
    try:
        with zipfile.ZipFile(io.BytesIO(data), mode="r") as archive:
            entry_names = set(archive.namelist())
    except (zipfile.BadZipFile, NotImplementedError, OSError, ValueError) as exc:
        raise ContentTypeMismatch from exc

    if _CONTENT_TYPES_ENTRY not in entry_names or required_part not in entry_names:
        raise ContentTypeMismatch


async def read_bounded(file: AsyncReadable, limit: int) -> bytes:
    """Read an uploaded stream up to ``limit`` bytes, reading at most ``limit + 1`` bytes."""
    if limit < 0:
        msg = "limit must be non-negative"
        raise ValueError(msg)

    chunks: list[bytes] = []
    remaining = limit + 1
    while remaining > 0:
        chunk = await file.read(remaining)
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)

    data = b"".join(chunks)
    if len(data) > limit:
        raise UploadTooLarge
    return data


@contextmanager
def staged_file(data: bytes, extension: SupportedExtension) -> Generator[Path]:
    """Write bytes to a fixed filename inside a temporary directory and clean up on exit."""
    with tempfile.TemporaryDirectory(prefix="starter-doc-") as tmp_dir:
        staged_path = Path(tmp_dir) / f"document{extension}"
        staged_path.write_bytes(data)
        yield staged_path


__all__ = [
    "DEFAULT_FILENAME",
    "MAX_FILENAME_LENGTH",
    "AsyncReadable",
    "ContentTypeMismatch",
    "SupportedExtension",
    "UnsupportedFileType",
    "UploadTooLarge",
    "check_content_matches",
    "check_extension",
    "read_bounded",
    "sanitize_filename",
    "staged_file",
]
