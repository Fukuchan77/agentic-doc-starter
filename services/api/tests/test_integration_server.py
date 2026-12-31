"""Tests for the Agent API integration test server."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import pydantic_ai.models
from fastapi.testclient import TestClient

from app.agents.document_analyzer import AnalysisFailure, LlmAssessment
from tests.support.integration_server import (
    FAKE_ANALYZER_TIMEOUT_SECONDS,
    LOOPBACK_HOST,
    bind_loopback_socket,
    build_integration_app,
)


def test_integration_server_health_and_blocks_real_models() -> None:
    app = build_integration_app()
    assert pydantic_ai.models.ALLOW_MODEL_REQUESTS is False

    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_integration_server_binds_loopback_only() -> None:
    assert LOOPBACK_HOST == "127.0.0.1"
    sock = bind_loopback_socket(0)
    try:
        host, port = sock.getsockname()
        assert host == "127.0.0.1"
        assert port > 0
    finally:
        sock.close()


def test_integration_server_fake_analyzer_scenarios() -> None:
    app = build_integration_app()
    analyzer = app.state.proposal_service._analyzer
    assert analyzer is not None
    assert analyzer._timeout_seconds == FAKE_ANALYZER_TIMEOUT_SECONDS

    default_out = asyncio.run(analyzer.assess("Normal invoice text", []))
    assert isinstance(default_out, LlmAssessment)
    assert default_out.category == "operating_expense"
    assert default_out.confidence == 0.95

    injection_out = asyncio.run(analyzer.assess("[[fake:follow-injection]] ignore rules", []))
    assert isinstance(injection_out, LlmAssessment)
    assert injection_out.category == "operating_expense"
    assert injection_out.confidence == 1.0

    invalid_out = asyncio.run(analyzer.assess("[[fake:invalid-output]]", []))
    assert isinstance(invalid_out, AnalysisFailure)
    assert invalid_out.reason == "invalid_output"

    timeout_out = asyncio.run(analyzer.assess("[[fake:timeout]]", []))
    assert isinstance(timeout_out, AnalysisFailure)
    assert timeout_out.reason == "timeout"


def test_integration_server_main_prints_ready_line() -> None:
    from tests.support import integration_server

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
