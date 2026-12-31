"""Integration test server for services/doc with a pypdfium2-backed parser."""

from __future__ import annotations

import socket
import sys
from typing import TYPE_CHECKING

import uvicorn

from app.main import DocAppOverrides, create_app
from tests.support.pdfium_parser import PdfiumDocumentParser

if TYPE_CHECKING:
    from fastapi import FastAPI

LOOPBACK_HOST = "127.0.0.1"


def build_integration_app() -> FastAPI:
    """Build the Document Service app with the lightweight pypdfium2 parser."""
    return create_app(DocAppOverrides(parser=PdfiumDocumentParser()))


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
