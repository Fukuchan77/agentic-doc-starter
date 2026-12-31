"""Shared pytest configuration and fixtures for services/doc."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from app.main import create_app

if TYPE_CHECKING:
    from fastapi import FastAPI

_skipped_tests: list[str] = []


def pytest_sessionstart(session: pytest.Session) -> None:
    """Reset the skipped-test tracker at the start of each session."""
    _ = session
    _skipped_tests.clear()


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    """Record any skipped test phase."""
    if report.skipped:
        _skipped_tests.append(report.nodeid)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Fail the test session if any test was skipped."""
    if exitstatus == 0 and _skipped_tests:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.fixture
def app() -> FastAPI:
    """Return a fresh FastAPI application instance."""
    return create_app()
