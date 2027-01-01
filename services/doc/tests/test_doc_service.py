"""Hermetic unit tests (HF_HUB_OFFLINE=1) for services/doc HTTP endpoints."""

from __future__ import annotations

import hashlib
import io
from typing import TYPE_CHECKING

import openpyxl
import pytest
from docling.datamodel.base_models import InputFormat
from fastapi.testclient import TestClient
from pptx import Presentation

from app.config import DocSettings
from app.grounding import EvidenceBox
from app.main import DocAppOverrides, create_app
from app.parsing import ParsedChunk, ParsedDocument, build_document_converter

if TYPE_CHECKING:
    from pathlib import Path


def _make_pptx_bytes() -> bytes:
    prs = Presentation()
    prs.slides.add_slide(prs.slide_layouts[0])
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _make_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws["A1"] = "total"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class _GroundedTwoChunkParser:
    def __init__(self) -> None:
        self.staged_paths: list[Path] = []

    def parse(self, path: Path) -> ParsedDocument:
        self.staged_paths.append(path)
        assert path.exists()
        return ParsedDocument(
            chunks=[
                ParsedChunk(
                    node_id="chunk-0",
                    text="Invoice header text",
                    evidence=[
                        EvidenceBox(
                            page_number=1,
                            x0=0.1,
                            y0=0.1,
                            x1=0.5,
                            y1=0.2,
                            snippet="Invoice header text",
                        )
                    ],
                ),
                ParsedChunk(
                    node_id="chunk-1",
                    text="Subtotal 100000",
                    evidence=[
                        EvidenceBox(
                            page_number=1,
                            x0=0.1,
                            y0=0.3,
                            x1=0.6,
                            y1=0.4,
                            snippet="Subtotal 100000",
                        )
                    ],
                ),
            ]
        )


class _UnreachableParser:
    def parse(self, path: Path) -> ParsedDocument:
        msg = f"parser must not run for {path.suffix}"
        raise AssertionError(msg)


def test_health_returns_ok_with_no_store() -> None:
    client = TestClient(create_app())
    response = client.get("/health")
    assert response.status_code == 200
    assert response.headers.get("cache-control") == "no-store"
    assert response.json() == {"status": "ok"}


def test_converter_allows_only_the_supported_formats() -> None:
    converter = build_document_converter(DocSettings())
    assert set(converter.allowed_formats) == {InputFormat.PDF, InputFormat.PPTX, InputFormat.XLSX}


def test_parse_accepts_pdf_and_returns_grounded_chunks_and_sha256() -> None:
    parser = _GroundedTwoChunkParser()
    application = create_app(DocAppOverrides(parser=parser))
    client = TestClient(application)

    pdf_bytes = b"%PDF-1.7 invoice sample content"
    response = client.post(
        "/api/v1/parse",
        files={"file": ("invoice.pdf", pdf_bytes, "application/pdf")},
    )

    assert response.status_code == 200
    assert response.headers.get("cache-control") == "no-store"
    payload = response.json()
    expected_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
    assert len(expected_sha256) == 64
    assert payload == {
        "filename": "invoice.pdf",
        "sha256": expected_sha256,
        "chunk_count": 2,
        "chunks": [
            {
                "node_id": "chunk-0",
                "text": "Invoice header text",
                "evidence": [
                    {
                        "page_number": 1,
                        "x0": 0.1,
                        "y0": 0.1,
                        "x1": 0.5,
                        "y1": 0.2,
                        "snippet": "Invoice header text",
                    }
                ],
            },
            {
                "node_id": "chunk-1",
                "text": "Subtotal 100000",
                "evidence": [
                    {
                        "page_number": 1,
                        "x0": 0.1,
                        "y0": 0.3,
                        "x1": 0.6,
                        "y1": 0.4,
                        "snippet": "Subtotal 100000",
                    }
                ],
            },
        ],
    }
    assert len(parser.staged_paths) == 1
    assert parser.staged_paths[0].name == "document.pdf"
    assert not parser.staged_paths[0].exists()


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("sample.pdf", b"%PDF-1.7 minimal"),
        ("SAMPLE.PDF", b"%PDF-1.7 uppercase"),
        ("deck.pptx", _make_pptx_bytes()),
        ("sheet.xlsx", _make_xlsx_bytes()),
    ],
)
def test_parse_accepts_all_supported_extensions_with_matching_content(
    filename: str,
    content: bytes,
) -> None:
    application = create_app(DocAppOverrides(parser=_GroundedTwoChunkParser()))
    client = TestClient(application)

    response = client.post(
        "/api/v1/parse",
        files={"file": (filename, content, "application/octet-stream")},
    )
    assert response.status_code == 200
    assert response.headers.get("cache-control") == "no-store"
    assert response.json()["sha256"] == hashlib.sha256(content).hexdigest()


# DOCX, CSV and HTML are refused because Docling reports no page coordinates for them.
@pytest.mark.parametrize("extension", [".exe", ".docx", ".csv", ".html"])
def test_parse_rejects_unsupported_extension_without_calling_parser(extension: str) -> None:
    application = create_app(DocAppOverrides(parser=_UnreachableParser()))
    client = TestClient(application)

    response = client.post(
        "/api/v1/parse",
        files={"file": (f"document{extension}", b"content", "application/octet-stream")},
    )
    assert response.status_code == 415
    assert response.headers.get("cache-control") == "no-store"
    assert response.json()["code"] == "UNSUPPORTED_FILE_TYPE"


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("spoofed.pdf", b"PK\x03\x04not-a-pdf"),
        ("spoofed.xlsx", b"%PDF-1.7 not-an-xlsx"),
        ("spoofed.pptx", _make_xlsx_bytes()),
        ("spoofed.xlsx", _make_pptx_bytes()),
    ],
)
def test_parse_rejects_content_mismatch_without_calling_parser(
    filename: str,
    content: bytes,
) -> None:
    application = create_app(DocAppOverrides(parser=_UnreachableParser()))
    client = TestClient(application)

    response = client.post(
        "/api/v1/parse",
        files={"file": (filename, content, "application/octet-stream")},
    )
    assert response.status_code == 415
    assert response.headers.get("cache-control") == "no-store"
    assert response.json()["code"] == "CONTENT_TYPE_MISMATCH"


def test_parse_rejects_oversized_upload_with_413_and_no_store() -> None:
    settings = DocSettings(doc_max_upload_bytes=1024)
    application = create_app(DocAppOverrides(settings=settings, parser=_UnreachableParser()))
    client = TestClient(application)

    payload = b"%PDF-" + b"a" * (1024 - len(b"%PDF-") + 1)
    assert len(payload) == 1025
    response = client.post(
        "/api/v1/parse",
        files={"file": ("big.pdf", payload, "application/pdf")},
    )
    assert response.status_code == 413
    assert response.headers.get("cache-control") == "no-store"
    assert response.json()["code"] == "FILE_TOO_LARGE"


def test_parse_accepts_upload_at_exact_size_limit() -> None:
    settings = DocSettings(doc_max_upload_bytes=1024)
    application = create_app(DocAppOverrides(settings=settings, parser=_GroundedTwoChunkParser()))
    client = TestClient(application)

    payload = b"%PDF-" + b"a" * (1024 - len(b"%PDF-"))
    assert len(payload) == 1024
    response = client.post(
        "/api/v1/parse",
        files={"file": ("exact.pdf", payload, "application/pdf")},
    )
    assert response.status_code == 200
    assert response.headers.get("cache-control") == "no-store"


def test_parse_sanitizes_traversal_filename_and_cleans_up_staged_file() -> None:
    parser = _GroundedTwoChunkParser()
    application = create_app(DocAppOverrides(parser=parser))
    client = TestClient(application)

    response = client.post(
        "/api/v1/parse",
        files={"file": ("../../etc/passwd.pdf", b"%PDF-1.7 body", "application/pdf")},
    )
    assert response.status_code == 200
    assert response.json()["filename"] == "passwd.pdf"
    assert len(parser.staged_paths) == 1
    assert parser.staged_paths[0].name == "document.pdf"
    assert "passwd" not in str(parser.staged_paths[0])
    assert not parser.staged_paths[0].exists()
