"""Hermetic unit tests (HF_HUB_OFFLINE=1) for services/doc."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from docling.datamodel.base_models import InputFormat
from fastapi.testclient import TestClient

from app.config import DocSettings
from app.main import create_app, get_parser
from app.parsing import (
    DocumentParsingError,
    ParsedChunk,
    ParsedDocument,
    build_document_converter,
)

if TYPE_CHECKING:
    from pathlib import Path


class _FakeParser:
    def parse(self, path: Path) -> ParsedDocument:
        return ParsedDocument(
            chunks=[ParsedChunk(node_id="node-1", text=f"Parsed {path.name}", evidence=[])]
        )


class _UnreachableParser:
    def parse(self, path: Path) -> ParsedDocument:
        msg = f"parser must not run for {path.suffix}"
        raise AssertionError(msg)


# DOCX, CSV and HTML are refused because Docling reports no page coordinates for them.
@pytest.mark.parametrize("extension", [".exe", ".docx", ".csv", ".html"])
def test_parse_rejects_unsupported_extension(extension: str) -> None:
    application = create_app()
    application.dependency_overrides[get_parser] = _UnreachableParser
    client = TestClient(application)

    response = client.post(
        "/api/v1/parse",
        files={"file": (f"document{extension}", b"content", "application/octet-stream")},
    )
    assert response.status_code == 415


@pytest.mark.parametrize("extension", [".pdf", ".pptx", ".xlsx"])
def test_parse_accepts_supported_extension(extension: str) -> None:
    application = create_app()
    application.dependency_overrides[get_parser] = _FakeParser
    client = TestClient(application)

    response = client.post(
        "/api/v1/parse",
        files={"file": (f"document{extension}", b"content", "application/octet-stream")},
    )
    assert response.status_code == 200


def test_converter_allows_only_the_supported_formats() -> None:
    converter = build_document_converter(DocSettings())
    assert set(converter.allowed_formats) == {InputFormat.PDF, InputFormat.PPTX, InputFormat.XLSX}


def test_parse_accepts_pdf_with_fake_parser() -> None:
    application = create_app()
    application.dependency_overrides[get_parser] = _FakeParser
    client = TestClient(application)

    response = client.post(
        "/api/v1/parse",
        files={"file": ("invoice.pdf", b"%PDF-1.7 sample", "application/pdf")},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["filename"] == "invoice.pdf"
    assert payload["chunk_count"] == 1


class _FailingParser:
    def parse(self, path: Path) -> ParsedDocument:
        msg = f"cannot open {path}"
        raise DocumentParsingError(msg)


def test_parse_failure_does_not_leak_the_staged_path() -> None:
    application = create_app()
    application.dependency_overrides[get_parser] = _FailingParser
    client = TestClient(application)

    response = client.post(
        "/api/v1/parse",
        files={"file": ("broken.pdf", b"%PDF-1.7 broken", "application/pdf")},
    )
    assert response.status_code == 422
    assert response.json() == {"detail": "DOCUMENT_PARSE_FAILED"}
