"""Unit tests for sanitized error responses and Cache-Control headers in services/doc."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from fastapi.testclient import TestClient

from app.config import DocSettings
from app.main import DocAppOverrides, create_app
from app.parsing import DocumentParser, DocumentParsingError, ParsedDocument

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


class _LeakyDoclingErrorParser:
    def parse(self, path: Path) -> ParsedDocument:
        cause = RuntimeError(
            f"Docling backend crashed on {path} at /Users/alice/private/doc.pdf\n"
            "Traceback (most recent call last):\n"
            '  File "/tmp/internal/docling.py", line 42'
        )
        msg = f"Docling parsing failed for {path} (/Users/alice/private/doc.pdf)"
        raise DocumentParsingError(msg) from cause


class _UnexpectedCrashParser:
    def parse(self, path: Path) -> ParsedDocument:
        msg = f"unexpected crash at {path} /Users/bob/secret Traceback"
        raise RuntimeError(msg)


def test_parse_error_returns_422_fixed_message_without_leaking_paths_or_tracebacks(
    caplog: pytest.LogCaptureFixture,
) -> None:
    application = create_app(DocAppOverrides(parser=_LeakyDoclingErrorParser()))
    client = TestClient(application)

    with caplog.at_level(logging.WARNING):
        response = client.post(
            "/api/v1/parse",
            files={"file": ("broken.pdf", b"%PDF-1.7 broken", "application/pdf")},
        )

    assert response.status_code == 422
    assert response.headers.get("cache-control") == "no-store"
    payload = response.json()
    assert payload == {
        "code": "DOCUMENT_PARSE_FAILED",
        "message": "Document parsing failed.",
    }
    raw_text = response.text
    for forbidden in (
        "/tmp",  # noqa: S108 - asserting temp paths never leak
        "/Users",
        "Traceback",
        "Docling backend crashed",
        "private/doc.pdf",
    ):
        assert forbidden not in raw_text

    # Logs must record only the exception type, never the staged path or message.
    log_text = caplog.text
    assert "RuntimeError" in log_text
    assert "/tmp" not in log_text  # noqa: S108 - asserting temp paths never leak
    assert "/Users" not in log_text
    assert "private/doc.pdf" not in log_text


def test_arbitrary_parser_exception_returns_422_without_leaking_its_message(
    caplog: pytest.LogCaptureFixture,
) -> None:
    application = create_app(DocAppOverrides(parser=_UnexpectedCrashParser()))
    client = TestClient(application, raise_server_exceptions=False)

    with caplog.at_level(logging.WARNING):
        response = client.post(
            "/api/v1/parse",
            files={"file": ("crash.pdf", b"%PDF-1.7 crash", "application/pdf")},
        )

    assert response.status_code == 422
    assert response.headers.get("cache-control") == "no-store"
    assert response.json() == {
        "code": "DOCUMENT_PARSE_FAILED",
        "message": "Document parsing failed.",
    }
    assert "RuntimeError" in caplog.text
    for forbidden in ("/Users", "unexpected crash"):
        assert forbidden not in response.text
        assert forbidden not in caplog.text


def test_parser_construction_failure_stays_500_without_leaking_its_message(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def _broken_factory(_settings: DocSettings) -> DocumentParser:
        msg = "tokenizer missing at /Users/bob/secret"
        raise OSError(msg)

    application = create_app(DocAppOverrides(parser_factory=_broken_factory))
    client = TestClient(application, raise_server_exceptions=False)

    with caplog.at_level(logging.ERROR):
        response = client.post(
            "/api/v1/parse",
            files={"file": ("ok.pdf", b"%PDF-1.7 ok", "application/pdf")},
        )

    assert response.status_code == 500
    assert response.headers.get("cache-control") == "no-store"
    assert response.json() == {
        "code": "INTERNAL_ERROR",
        "message": "Internal server error.",
    }
    for forbidden in ("/Users", "tokenizer missing"):
        assert forbidden not in response.text
        assert forbidden not in caplog.text


def test_declared_oversized_body_is_rejected_before_it_is_read() -> None:
    settings = DocSettings(doc_max_upload_bytes=1024)
    application = create_app(DocAppOverrides(settings=settings, parser=_UnexpectedCrashParser()))
    client = TestClient(application)

    # The body is not valid multipart: reading it would fail differently from a 413.
    response = client.post(
        "/api/v1/parse",
        content=b"x" * (1024 + 64 * 1024 + 1),
        headers={"content-type": "multipart/form-data; boundary=b"},
    )

    assert response.status_code == 413
    assert response.json()["code"] == "FILE_TOO_LARGE"
    assert response.headers.get("cache-control") == "no-store"


def test_validation_error_returns_422_without_raw_input_and_with_no_store() -> None:
    application = create_app()
    client = TestClient(application)

    response = client.post("/api/v1/parse")

    assert response.status_code == 422
    assert response.headers.get("cache-control") == "no-store"
    payload = response.json()
    assert payload["code"] == "VALIDATION_FAILED"
    assert isinstance(payload["issues"], list)
    assert len(payload["issues"]) >= 1
    for issue in payload["issues"]:
        assert "input" not in issue
        assert "loc" in issue
        assert "msg" in issue
        assert "type" in issue


def test_unknown_route_returns_404_error_envelope_with_no_store() -> None:
    application = create_app()
    client = TestClient(application)

    response = client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    assert response.headers.get("cache-control") == "no-store"
    assert response.json() == {
        "code": "NOT_FOUND",
        "message": "Not Found",
    }
