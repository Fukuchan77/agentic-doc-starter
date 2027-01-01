"""Integration test server for services/api with a scenario-driven fake analyzer."""

from __future__ import annotations

import socket
import sys
from typing import TYPE_CHECKING

import pydantic_ai.models
import uvicorn

from app.agents.document_analyzer import PydanticAiDocumentAnalyzer
from app.config.settings import Settings
from app.main import AppOverrides, create_app
from tests.support.fake_models import FakeDocumentModel

if TYPE_CHECKING:
    from fastapi import FastAPI

LOOPBACK_HOST = "127.0.0.1"
FAKE_ANALYZER_TIMEOUT_SECONDS = 1.0


def build_integration_settings() -> Settings:
    """Return local settings suitable for the isolated integration server."""
    return Settings(
        app_env="local",
        access_guard="dev_headers",
    )


def build_integration_app() -> FastAPI:
    """Build the Agent API app with real model requests blocked and a fake analyzer."""
    pydantic_ai.models.ALLOW_MODEL_REQUESTS = False
    settings = build_integration_settings()
    fake_model = FakeDocumentModel(
        default_category="operating_expense",
        default_summary="Parsed business document summary.",
        default_confidence=0.95,
        timeout_delay_seconds=5.0,
    )
    analyzer = PydanticAiDocumentAnalyzer(
        settings=settings,
        timeout_seconds=FAKE_ANALYZER_TIMEOUT_SECONDS,
        model=fake_model.as_function_model(),
    )
    return create_app(AppOverrides(settings=settings, analyzer=analyzer))


def bind_loopback_socket(port: int = 0) -> socket.socket:
    """Bind a TCP socket exclusively to 127.0.0.1."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((LOOPBACK_HOST, port))
    sock.listen(128)
    return sock


def main() -> None:
    """Start uvicorn on 127.0.0.1 with an ephemeral port and print READY <port>."""
    sock = bind_loopback_socket(0)
    port = int(sock.getsockname()[1])
    app = build_integration_app()
    config = uvicorn.Config(app, host=LOOPBACK_HOST, port=port, log_level="warning")
    server = uvicorn.Server(config)

    print(f"READY {port}", flush=True)  # noqa: T201 - parent test harness reads readiness line
    try:
        server.run(sockets=[sock])
    finally:
        sock.close()


if __name__ == "__main__":
    main()
    sys.exit(0)
