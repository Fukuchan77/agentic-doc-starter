"""Unit tests for upload validation, OOXML sniffing, bounded reads, and temp staging."""

from __future__ import annotations

import io
import warnings
import zipfile
from pathlib import Path

import openpyxl
import pypdfium2 as pdfium
import pytest
from pptx import Presentation

from app.errors import ContentTypeMismatch, DomainError, UnsupportedFileType, UploadTooLarge
from app.uploads import (
    SupportedExtension,
    check_content_matches,
    check_extension,
    read_bounded,
    sanitize_filename,
    staged_file,
)


def _make_real_pdf() -> bytes:
    pdf = pdfium.PdfDocument.new()
    pdf.new_page(200, 200)  # pyright: ignore[reportUnknownMemberType]  # pypdfium2 lacks param types
    buffer = io.BytesIO()
    pdf.save(buffer)  # pyright: ignore[reportUnknownMemberType]  # pypdfium2 lacks param types
    pdf.close()
    return buffer.getvalue()


def _make_real_pptx() -> bytes:
    prs = Presentation()
    prs.slides.add_slide(prs.slide_layouts[0])
    buffer = io.BytesIO()
    prs.save(buffer)
    return buffer.getvalue()


def _make_real_xlsx() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws["A1"] = "amount"
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _make_zip(entries: list[tuple[str, bytes]]) -> bytes:
    buffer = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name, content in entries:
                zf.writestr(name, content)
    return buffer.getvalue()


class _CountingAsyncReader:
    """Fake async reader that tracks total bytes read and serves bounded chunks."""

    def __init__(self, payload: bytes, max_chunk: int | None = None) -> None:
        self._payload = payload
        self._offset = 0
        self._max_chunk = max_chunk
        self.bytes_read = 0

    async def read(self, size: int = -1) -> bytes:
        if self._offset >= len(self._payload):
            return b""
        if size < 0:
            end = len(self._payload)
        else:
            step = size if self._max_chunk is None else min(size, self._max_chunk)
            end = min(len(self._payload), self._offset + step)
        chunk = self._payload[self._offset : end]
        self._offset = end
        self.bytes_read += len(chunk)
        return chunk


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("invoice.pdf", ".pdf"),
        ("deck.pptx", ".pptx"),
        ("ledger.xlsx", ".xlsx"),
        ("INVOICE.PDF", ".pdf"),
        ("Deck.PPTX", ".pptx"),
        ("Ledger.Xlsx", ".xlsx"),
        ("../../etc/passwd.pdf", ".pdf"),
        (r"a\b.pdf", ".pdf"),
        ("a" * 300 + ".pdf", ".pdf"),
    ],
)
def test_check_extension_accepts_supported_extensions(
    filename: str,
    expected: SupportedExtension,
) -> None:
    assert check_extension(filename) == expected


@pytest.mark.parametrize(
    "filename",
    [
        "report.docx",
        "table.csv",
        "page.html",
        "payload.exe",
        "README",
        "",
        None,
        ".",
        "..",
        ".pdf",
    ],
)
def test_check_extension_rejects_unsupported_extensions(filename: str | None) -> None:
    with pytest.raises(UnsupportedFileType) as exc_info:
        check_extension(filename)
    assert isinstance(exc_info.value, DomainError)
    assert exc_info.value.status == 415
    assert exc_info.value.code == "UNSUPPORTED_FILE_TYPE"


def test_check_content_matches_accepts_real_documents() -> None:
    check_content_matches(".pdf", _make_real_pdf())
    check_content_matches(".pptx", _make_real_pptx())
    check_content_matches(".xlsx", _make_real_xlsx())


@pytest.mark.parametrize(
    ("extension", "payload"),
    [
        (".pdf", b"PK\x03\x04not-a-pdf"),
        (".pdf", _make_real_pptx()),
        (".pdf", b""),
        (".pdf", b"plain text"),
        (".xlsx", b"%PDF-1.7 fake"),
        (".xlsx", _make_real_pptx()),
        (
            ".xlsx",
            _make_zip([("[Content_Types].xml", b"<Types/>"), ("word/document.xml", b"<w/>")]),
        ),
        (".xlsx", _make_zip([("hello.txt", b"world")])),
        (".pptx", b"%PDF-1.7 fake"),
        (".pptx", _make_real_xlsx()),
        (
            ".pptx",
            _make_zip([("[Content_Types].xml", b"<Types/>"), ("word/document.xml", b"<w/>")]),
        ),
        (".pptx", _make_zip([("hello.txt", b"world")])),
    ],
)
def test_check_content_matches_rejects_mismatched_content(
    extension: SupportedExtension,
    payload: bytes,
) -> None:
    with pytest.raises(ContentTypeMismatch) as exc_info:
        check_content_matches(extension, payload)
    assert isinstance(exc_info.value, DomainError)
    assert exc_info.value.status == 415
    assert exc_info.value.code == "CONTENT_TYPE_MISMATCH"


@pytest.mark.parametrize(
    ("extension", "main_part"),
    [
        (".pptx", "ppt/presentation.xml"),
        (".xlsx", "xl/workbook.xml"),
    ],
)
def test_check_content_matches_handles_reordered_and_large_prefix_zip_entries(
    extension: SupportedExtension,
    main_part: str,
) -> None:
    large_prefix = b"X" * (12 * 1024)
    reordered = _make_zip(
        [
            ("media/blob.bin", large_prefix),
            ("docProps/core.xml", b"<core/>"),
            (main_part, b"<main/>"),
            ("[Content_Types].xml", b"<Types/>"),
        ]
    )
    check_content_matches(extension, reordered)


@pytest.mark.parametrize(
    ("extension", "main_part"),
    [
        (".pptx", "ppt/presentation.xml"),
        (".xlsx", "xl/workbook.xml"),
    ],
)
def test_check_content_matches_handles_duplicate_zip_entries(
    extension: SupportedExtension,
    main_part: str,
) -> None:
    duplicated = _make_zip(
        [
            ("[Content_Types].xml", b"<Types/>"),
            ("[Content_Types].xml", b"<Types/>"),
            (main_part, b"<main/>"),
            (main_part, b"<main/>"),
        ]
    )
    check_content_matches(extension, duplicated)


@pytest.mark.parametrize(
    ("extension", "entries"),
    [
        (".pptx", [("ppt/presentation.xml", b"<p/>")]),
        (".pptx", [("[Content_Types].xml", b"<Types/>")]),
        (".xlsx", [("xl/workbook.xml", b"<w/>")]),
        (".xlsx", [("[Content_Types].xml", b"<Types/>")]),
    ],
)
def test_check_content_matches_rejects_missing_ooxml_parts(
    extension: SupportedExtension,
    entries: list[tuple[str, bytes]],
) -> None:
    payload = _make_zip(entries)
    with pytest.raises(ContentTypeMismatch) as exc_info:
        check_content_matches(extension, payload)
    assert exc_info.value.status == 415


@pytest.mark.parametrize("extension", [".pptx", ".xlsx"])
@pytest.mark.parametrize(
    "corrupt_payload",
    [
        b"",
        b"PK\x03\x04truncated-zip-header",
        b"not a zip archive at all",
    ],
)
def test_check_content_matches_rejects_corrupt_zip(
    extension: SupportedExtension,
    corrupt_payload: bytes,
) -> None:
    with pytest.raises(ContentTypeMismatch) as exc_info:
        check_content_matches(extension, corrupt_payload)
    assert exc_info.value.status == 415


def test_check_content_matches_rejects_unsupported_zip_version() -> None:
    """zipfile raises NotImplementedError, not BadZipFile, for a future ZIP version."""
    payload = bytearray(_make_zip([("[Content_Types].xml", b"<Types/>"), ("xl/workbook.xml", b"")]))
    version_needed = payload.index(b"PK\x01\x02") + 6
    payload[version_needed] = 99

    with pytest.raises(ContentTypeMismatch) as exc_info:
        check_content_matches(".xlsx", bytes(payload))
    assert exc_info.value.status == 415


def test_check_content_matches_never_decompresses_zip_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pptx_bytes = _make_real_pptx()
    xlsx_bytes = _make_real_xlsx()

    def _forbid(*_args: object, **_kwargs: object) -> object:
        msg = "ZIP entry decompression must not be called during sniffing"
        raise AssertionError(msg)

    monkeypatch.setattr(zipfile.ZipFile, "open", _forbid)
    monkeypatch.setattr(zipfile.ZipFile, "read", _forbid)
    monkeypatch.setattr(zipfile.ZipFile, "extract", _forbid)
    monkeypatch.setattr(zipfile.ZipFile, "extractall", _forbid)

    check_content_matches(".pptx", pptx_bytes)
    check_content_matches(".xlsx", xlsx_bytes)


async def test_read_bounded_accepts_exact_limit_and_empty_file() -> None:
    exact_payload = b"a" * 64
    reader = _CountingAsyncReader(exact_payload)
    assert await read_bounded(reader, 64) == exact_payload
    assert reader.bytes_read == 64

    empty_reader = _CountingAsyncReader(b"")
    assert await read_bounded(empty_reader, 64) == b""
    assert empty_reader.bytes_read == 0


async def test_read_bounded_rejects_limit_plus_one_without_reading_further() -> None:
    oversized_payload = b"x" * 1024
    reader = _CountingAsyncReader(oversized_payload)
    with pytest.raises(UploadTooLarge) as exc_info:
        await read_bounded(reader, 64)
    assert isinstance(exc_info.value, DomainError)
    assert exc_info.value.status == 413
    assert exc_info.value.code == "FILE_TOO_LARGE"
    assert reader.bytes_read == 65


async def test_read_bounded_stops_at_limit_plus_one_with_chunked_reader() -> None:
    oversized_payload = b"y" * 500
    reader = _CountingAsyncReader(oversized_payload, max_chunk=10)
    with pytest.raises(UploadTooLarge):
        await read_bounded(reader, 25)
    assert reader.bytes_read == 26


async def test_read_bounded_rejects_negative_limit() -> None:
    reader = _CountingAsyncReader(b"abc")
    with pytest.raises(ValueError, match="non-negative"):
        await read_bounded(reader, -1)


def test_sanitize_filename_strips_traversal_and_truncates_to_255() -> None:
    assert sanitize_filename("../../etc/passwd.pdf") == "passwd.pdf"
    assert sanitize_filename(r"a\b.pdf") == Path(r"a\b.pdf").name
    assert sanitize_filename("nested/dir/../../secret.pdf") == "secret.pdf"
    assert sanitize_filename(None) == "upload.bin"
    assert sanitize_filename("") == "upload.bin"
    assert sanitize_filename(".") == "upload.bin"
    assert sanitize_filename("..") == "upload.bin"
    assert sanitize_filename("/") == "upload.bin"

    exact_255 = "a" * 251 + ".pdf"
    assert len(exact_255) == 255
    assert sanitize_filename(exact_255) == exact_255

    over_255 = "b" * 252 + ".pdf"
    assert len(over_255) == 256
    sanitized = sanitize_filename(over_255)
    assert len(sanitized) == 255
    assert sanitized == over_255[:255]


def test_staged_file_uses_fixed_name_and_cleans_up_on_success() -> None:
    payload = b"%PDF-1.7 sample"
    with staged_file(payload, ".pdf") as path:
        assert path.name == "document.pdf"
        assert path.exists()
        assert path.read_bytes() == payload
        staged_dir = path.parent
        staged_path = path

    assert not staged_path.exists()
    assert not staged_dir.exists()


def test_staged_file_cleans_up_on_exception() -> None:
    captured: list[Path] = []

    def _stage_and_fail() -> None:
        with staged_file(b"data", ".xlsx") as path:
            captured.append(path)
            assert path.name == "document.xlsx"
            assert path.exists()
            msg = "boom"
            raise RuntimeError(msg)

    with pytest.raises(RuntimeError, match="boom"):
        _stage_and_fail()

    assert len(captured) == 1
    staged_path = captured[0]
    assert not staged_path.exists()
    assert not staged_path.parent.exists()
