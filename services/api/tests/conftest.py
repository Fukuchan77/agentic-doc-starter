"""Shared pytest configuration and test-harness guards for services/api."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pydantic_ai.models
import pytest
from fastapi.testclient import TestClient

if TYPE_CHECKING:
    from fastapi import FastAPI

pydantic_ai.models.ALLOW_MODEL_REQUESTS = False

_SKIP_TRACKER_KEY: pytest.StashKey[_SkipTracker] = pytest.StashKey()


class _SkipTracker:
    """Record skipped tests across a pytest session."""

    def __init__(self) -> None:
        self.skipped = 0

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.skipped:
            self.skipped += 1


def pytest_configure(config: pytest.Config) -> None:
    tracker = _SkipTracker()
    config.stash[_SKIP_TRACKER_KEY] = tracker
    config.pluginmanager.register(tracker, name="skip_zero_tracker")


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    tracker = session.config.stash.get(_SKIP_TRACKER_KEY, None)
    if tracker is not None and tracker.skipped > 0 and exitstatus == int(pytest.ExitCode.OK):
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def dev_headers(
    *,
    tenant_id: str = "tenant-local",
    actor_id: str = "workflow-bot",
    roles: str = "workflow",
) -> dict[str, str]:
    """Build development identity headers for authenticated test requests."""
    return {
        "X-Dev-Tenant-Id": tenant_id,
        "X-Dev-Actor-Id": actor_id,
        "X-Dev-Roles": roles,
    }


@pytest.fixture(autouse=True)
def _default_dev_access_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """Default to local dev_headers guard in tests unless overridden."""
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("ACCESS_GUARD", "dev_headers")


@pytest.fixture
def api_app() -> FastAPI:
    """Create a fresh FastAPI application instance with isolated state."""
    from app.main import create_app

    return create_app()


@pytest.fixture
def api_client(api_app: FastAPI) -> TestClient:
    """Return a TestClient bound to a fresh application instance."""
    return TestClient(api_app)
