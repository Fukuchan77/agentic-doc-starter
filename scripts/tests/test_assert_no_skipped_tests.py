"""Tests for scripts/assert-no-skipped-tests.mjs."""
# ruff: noqa: S101, S603, D103

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "assert-no-skipped-tests.mjs"
NODE = shutil.which("node")


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    assert NODE is not None
    return subprocess.run(
        [NODE, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_passes_when_no_skipped_or_todo_tests(tmp_path: Path) -> None:
    report = tmp_path / "report.json"
    report.write_text(json.dumps({"numPendingTests": 0, "numTodoTests": 0}), encoding="utf-8")

    result = _run(str(report))
    assert result.returncode == 0


def test_fails_with_exit_1_when_pending_tests_present(tmp_path: Path) -> None:
    report = tmp_path / "report.json"
    report.write_text(json.dumps({"numPendingTests": 1, "numTodoTests": 0}), encoding="utf-8")

    result = _run(str(report))
    assert result.returncode == 1
    assert "pending=1" in result.stderr


def test_fails_with_exit_1_when_todo_tests_present(tmp_path: Path) -> None:
    report = tmp_path / "report.json"
    report.write_text(json.dumps({"numPendingTests": 0, "numTodoTests": 2}), encoding="utf-8")

    result = _run(str(report))
    assert result.returncode == 1
    assert "todo=2" in result.stderr


def test_fails_with_exit_2_when_report_missing(tmp_path: Path) -> None:
    result = _run(str(tmp_path / "missing.json"))
    assert result.returncode == 2


def test_fails_with_exit_2_when_report_invalid_json(tmp_path: Path) -> None:
    report = tmp_path / "broken.json"
    report.write_text("{not-json", encoding="utf-8")

    result = _run(str(report))
    assert result.returncode == 2


def test_fails_with_exit_2_when_no_arguments_given() -> None:
    result = _run()
    assert result.returncode == 2
