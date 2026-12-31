"""Shared pytest configuration and test-harness guards for services/api."""

from __future__ import annotations

import pydantic_ai.models
import pytest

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
