"""Hermetic unit tests (HF_HUB_OFFLINE=1) for services/doc."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi.testclient import TestClient
from llama_index.core.schema import TextNode

from app.main import create_app, get_parser
from app.parsing import DocumentParsingError

if TYPE_CHECKING:
    from pathlib import Path

    from llama_index.core.schema import BaseNode


class _FakeParser:
    def parse(self, path: Path) -> list[BaseNode]:
        return [TextNode(id_="node-1", text=f"Parsed {path.name}")]


def test_parse_rejects_unsupported_extension() -> None:
    application = create_app()
    application.dependency_overrides[get_parser] = _FakeParser
    client = TestClient(application)

    response = client.post(
        "/api/v1/parse",
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
    )
    assert response.status_code == 415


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
    def parse(self, path: Path) -> list[BaseNode]:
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
