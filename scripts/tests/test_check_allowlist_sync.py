"""Tests for scripts/check-allowlist-sync.py."""
# ruff: noqa: S101, S603, D103

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "check-allowlist-sync.py"

REL_FILES = (
    Path("packages/config/src/model-allowlist.ts"),
    Path("services/api/app/config/settings.py"),
    Path("services/doc/app/config.py"),
)


def _copy_allowlist_tree(tmp_path: Path) -> Path:
    for rel in REL_FILES:
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / rel, dst)
    return tmp_path


def _run_sync(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root)],
        capture_output=True,
        text=True,
        check=False,
    )


def test_real_repository_allowlists_are_in_sync() -> None:
    result = _run_sync(REPO_ROOT)
    assert result.returncode == 0, result.stdout + result.stderr


def test_chat_model_drift_fails_and_reports_model_and_file(tmp_path: Path) -> None:
    root = _copy_allowlist_tree(tmp_path)
    ts_file = root / "packages/config/src/model-allowlist.ts"
    ts_file.write_text(
        ts_file.read_text(encoding="utf-8").replace(
            '"google:gemini-pro",',
            '"google:gemini-pro",\n  "google:gemini-extra",',
        ),
        encoding="utf-8",
    )

    result = _run_sync(root)
    combined = result.stdout + result.stderr
    assert result.returncode == 1
    assert "google:gemini-extra" in combined
    assert "model-allowlist.ts" in combined


def test_embedding_model_drift_fails_and_reports_model_and_file(tmp_path: Path) -> None:
    root = _copy_allowlist_tree(tmp_path)
    doc_file = root / "services/doc/app/config.py"
    doc_file.write_text(
        doc_file.read_text(encoding="utf-8").replace(
            '"cohere:embed-v4",',
            '"cohere:embed-v4",\n        "cohere:embed-v5",',
        ),
        encoding="utf-8",
    )

    result = _run_sync(root)
    combined = result.stdout + result.stderr
    assert result.returncode == 1
    assert "cohere:embed-v5" in combined
    assert "services/doc/app/config.py" in combined


def test_cloud_embeddings_exist_in_both_ts_and_doc_service() -> None:
    ts_text = (REPO_ROOT / "packages/config/src/model-allowlist.ts").read_text(encoding="utf-8")
    doc_text = (REPO_ROOT / "services/doc/app/config.py").read_text(encoding="utf-8")
    for spec in ("azure:text-embedding-3-large", "cohere:embed-v4"):
        assert spec in ts_text
        assert spec in doc_text


@pytest.mark.parametrize(
    "commented_out",
    ['/* "google:gemini-pro", */', '// "google:gemini-pro",', '/*\n  "google:gemini-pro",\n  */'],
)
def test_commented_out_ts_model_is_reported_as_drift(tmp_path: Path, commented_out: str) -> None:
    root = _copy_allowlist_tree(tmp_path)
    ts_file = root / "packages/config/src/model-allowlist.ts"
    text = ts_file.read_text(encoding="utf-8")
    assert '"google:gemini-pro",' in text
    ts_file.write_text(text.replace('"google:gemini-pro",', commented_out), encoding="utf-8")

    result = _run_sync(root)

    assert result.returncode == 1
    assert "google:gemini-pro" in result.stderr
