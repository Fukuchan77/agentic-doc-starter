"""Tests for the pypdfium2 test parser and Document Service integration server."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

from fastapi.testclient import TestClient

from tests.support.integration_server import (
    LOOPBACK_HOST,
    bind_loopback_socket,
    build_integration_app,
)
from tests.support.pdfium_parser import PdfiumDocumentParser

if TYPE_CHECKING:
    from pathlib import Path


def _build_minimal_pdf(*, text: str | None) -> bytes:
    """Create a valid 1-page PDF with optional Helvetica text."""
    stream = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET\n".encode("latin-1") if text else b""
    font_obj = b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n"
    resources = b"/Resources << /Font << /F1 4 0 R >> >>" if text else b"/Resources << >>"

    objects: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            + resources
            + b" /Contents 5 0 R >>\nendobj\n"
        ),
        font_obj,
        (
            f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"endstream\nendobj\n"
        ),
    ]

    header = b"%PDF-1.4\n"
    offsets: list[int] = []
    body = bytearray()
    pos = len(header)
    for obj in objects:
        offsets.append(pos)
        body.extend(obj)
        pos += len(obj)

    xref_pos = pos
    xref = [f"xref\n0 {len(objects) + 1}\n", "0000000000 65535 f \n"]
    xref.extend(f"{off:010d} 00000 n \n" for off in offsets)
    trailer = f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
    return header + bytes(body) + "".join(xref).encode("ascii") + trailer.encode("ascii")


def test_pdfium_parser_extracts_normalized_evidence_for_text_pdf(tmp_path: Path) -> None:
    pdf_path = tmp_path / "invoice.pdf"
    pdf_path.write_bytes(_build_minimal_pdf(text="Invoice Total 110000"))

    parser = PdfiumDocumentParser()
    parsed = parser.parse(pdf_path)

    assert len(parsed.chunks) == 1
    chunk = parsed.chunks[0]
    assert "Invoice Total 110000" in chunk.text
    assert len(chunk.evidence) >= 1

    box = chunk.evidence[0]
    assert box.page_number >= 1
    assert 0.0 <= box.x0 <= box.x1 <= 1.0
    assert 0.0 <= box.y0 <= box.y1 <= 1.0
    assert len(box.snippet) <= 500


def test_pdfium_parser_returns_empty_evidence_for_blank_pdf(tmp_path: Path) -> None:
    pdf_path = tmp_path / "blank.pdf"
    pdf_path.write_bytes(_build_minimal_pdf(text=None))

    parser = PdfiumDocumentParser()
    parsed = parser.parse(pdf_path)

    assert len(parsed.chunks) == 1
    assert parsed.chunks[0].evidence == []


def test_doc_integration_server_health_and_parse() -> None:
    app = build_integration_app()
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}

        pdf_bytes = _build_minimal_pdf(text="Hello Docling")
        parsed = client.post(
            "/api/v1/parse",
            files={"file": ("document.pdf", pdf_bytes, "application/pdf")},
        )
        assert parsed.status_code == 200
        data = parsed.json()
        assert data["chunk_count"] >= 1
        assert len(data["chunks"][0]["evidence"]) >= 1


def test_doc_integration_server_binds_loopback_and_prints_ready() -> None:
    from tests.support import integration_server

    assert LOOPBACK_HOST == "127.0.0.1"
    sock = bind_loopback_socket(0)
    try:
        host, port = sock.getsockname()
        assert host == "127.0.0.1"
        assert port > 0
    finally:
        sock.close()

    printed: list[str] = []

    def _capture_print(*args: object, **_kwargs: object) -> None:
        printed.append(" ".join(str(a) for a in args))

    with (
        patch.object(integration_server.uvicorn.Server, "run", return_value=None),
        patch("builtins.print", side_effect=_capture_print),
    ):
        integration_server.main()

    assert len(printed) == 1
    parts = printed[0].split()
    assert parts[0] == "READY"
    assert int(parts[1]) > 0
