"""Tests for scripts/check-origin-policy.py and scripts/mlx-serve.sh."""
# ruff: noqa: S101, S603

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "check-origin-policy.py"
MLX_SERVE_PATH = REPO_ROOT / "scripts" / "mlx-serve.sh"

MODEL_CONFIG_PATHS = (
    ".env.example",
    "docker-compose.yml",
    "mise.toml",
    "scripts/mlx-serve.sh",
    "packages/config/src/model-allowlist.ts",
    "services/api/app/config/settings.py",
    "services/doc/app/config.py",
)

PROHIBITED_TOKENS_SAMPLE = (
    "qwen",
    "deepseek",
    "glm-",
    "bge-",
    "kimi",
    "yi-",
)

PROHIBITED_OCR_PACKAGES = (
    "rapidocr",
    "rapidocr-onnxruntime",
    "paddleocr",
    "paddlepaddle",
)


def _run_policy_script(*args: str) -> subprocess.CompletedProcess[str]:
    """Execute check-origin-policy.py with the current Python interpreter."""
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _load_policy_module() -> ModuleType:
    """Import check-origin-policy.py as a module for unit assertions."""
    spec = importlib.util.spec_from_file_location("check_origin_policy", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_file(root: Path, rel_path: str, content: str) -> Path:
    """Write a UTF-8 file relative to root, creating parent directories."""
    target = root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


@pytest.mark.parametrize("rel_path", MODEL_CONFIG_PATHS)
def test_prohibited_token_in_each_config_file_fails(tmp_path: Path, rel_path: str) -> None:
    """Every monitored config file rejects prohibited tokens on non-comment lines."""
    _write_file(tmp_path, rel_path, "safe_line = true\nmodel = 'qwen-test'\n")

    result = _run_policy_script("--root", str(tmp_path))

    assert result.returncode == 1
    assert f"{rel_path}:2:" in result.stderr
    assert "qwen" in result.stderr


@pytest.mark.parametrize("token", PROHIBITED_TOKENS_SAMPLE)
def test_each_prohibited_token_is_detected(tmp_path: Path, token: str) -> None:
    """Each required prohibited origin token triggers a failure with file, line, and token."""
    _write_file(tmp_path, ".env.example", f"LLM_PROFILE_FAST=ollama:{token}2.5:7b\n")

    result = _run_policy_script("--root", str(tmp_path))

    assert result.returncode == 1
    assert ".env.example:1:" in result.stderr
    assert token in result.stderr


@pytest.mark.parametrize("mixed_case_token", ["Qwen", "DeepSeek", "KIMI"])
def test_prohibited_token_detection_is_case_insensitive(
    tmp_path: Path,
    mixed_case_token: str,
) -> None:
    """Mixed-case prohibited tokens are caught on non-comment lines."""
    _write_file(tmp_path, "docker-compose.yml", f"    image: example/{mixed_case_token}:latest\n")

    result = _run_policy_script("--root", str(tmp_path))

    assert result.returncode == 1
    assert "docker-compose.yml:1:" in result.stderr
    assert mixed_case_token.lower() in result.stderr


@pytest.mark.parametrize("rel_path", MODEL_CONFIG_PATHS)
def test_comment_lines_with_prohibited_tokens_are_exempt(tmp_path: Path, rel_path: str) -> None:
    """Comment lines starting with #, //, or * (including indented) are ignored."""
    content = (
        "# qwen deepseek glm- bge- kimi yi-\n"
        "  # indented qwen comment\n"
        "// deepseek comment\n"
        "    // indented kimi comment\n"
        "* bge- block comment\n"
        "   * indented yi- block comment\n"
        "SAFE_VALUE=granite4.2:8b\n"
    )
    _write_file(tmp_path, rel_path, content)

    result = _run_policy_script("--root", str(tmp_path))

    assert result.returncode == 0


@pytest.mark.parametrize(
    "lock_rel", ["services/api/uv.lock", "services/doc/uv.lock", "services/extra/uv.lock"]
)
@pytest.mark.parametrize("pkg", PROHIBITED_OCR_PACKAGES)
def test_prohibited_ocr_package_in_any_service_lockfile_fails(
    tmp_path: Path,
    lock_rel: str,
    pkg: str,
) -> None:
    """Any services/*/uv.lock containing a prohibited OCR package exits 1."""
    lock_content = (
        "version = 1\n\n"
        "[[package]]\n"
        'name = "starter-service"\n'
        'version = "0.1.0"\n'
        "dependencies = [\n"
        f'    {{ name = "{pkg}" }},\n'
        "]\n\n"
        "[[package]]\n"
        f'name = "{pkg}"\n'
        'version = "1.0.0"\n'
    )
    _write_file(tmp_path, lock_rel, lock_content)

    result = _run_policy_script("--root", str(tmp_path))

    assert result.returncode == 1
    assert lock_rel in result.stderr
    assert pkg in result.stderr


def test_transitive_prohibited_ocr_package_in_lockfile_fails(tmp_path: Path) -> None:
    """Transitive prohibited OCR packages in uv.lock are detected even when not direct deps."""
    lock_content = (
        "version = 1\n\n"
        "[[package]]\n"
        'name = "starter-doc-service"\n'
        'version = "0.1.0"\n'
        "dependencies = [\n"
        '    { name = "intermediate-lib" },\n'
        "]\n\n"
        "[[package]]\n"
        'name = "intermediate-lib"\n'
        'version = "0.2.0"\n'
        "dependencies = [\n"
        '    { name = "rapidocr-onnxruntime" },\n'
        "]\n\n"
        "[[package]]\n"
        'name = "rapidocr-onnxruntime"\n'
        'version = "1.4.0"\n'
    )
    _write_file(tmp_path, "services/doc/uv.lock", lock_content)

    result = _run_policy_script("--root", str(tmp_path))

    assert result.returncode == 1
    assert "services/doc/uv.lock" in result.stderr
    assert "rapidocr-onnxruntime" in result.stderr


def test_clean_lockfiles_pass(tmp_path: Path) -> None:
    """Clean uv.lock files without prohibited OCR packages exit 0."""
    clean_lock = 'version = 1\n\n[[package]]\nname = "fastapi"\nversion = "0.170.1"\n'
    _write_file(tmp_path, "services/api/uv.lock", clean_lock)
    _write_file(tmp_path, "services/doc/uv.lock", clean_lock)
    _write_file(tmp_path, "services/extra/uv.lock", clean_lock)

    result = _run_policy_script("--root", str(tmp_path))

    assert result.returncode == 0


@pytest.mark.parametrize(
    ("rel_path", "snippet"),
    [
        ("services/doc/app/parsing.py", "opts = OcrAutoOptions()\n"),
        ("services/doc/app/sub/ocr.py", "from docling import OcrAutoOptions\n"),
        ("services/doc/app/parsing.py", 'opts = OcrOptions(kind="auto")\n'),
        ("services/doc/app/parsing.py", "opts = OcrOptions(kind='auto')\n"),
        ("services/doc/app/parsing.py", "pdf_options = PdfPipelineOptions(ocr_options=None)\n"),
        ("services/doc/app/parsing.py", "pdf_options = PdfPipelineOptions(ocr_options = None)\n"),
    ],
)
def test_docling_ocr_auto_selection_fails(
    tmp_path: Path,
    rel_path: str,
    snippet: str,
) -> None:
    """Auto OCR options in services/doc/app/**/*.py fail the policy check."""
    _write_file(tmp_path, rel_path, snippet)

    result = _run_policy_script("--root", str(tmp_path))

    assert result.returncode == 1
    assert rel_path in result.stderr


def test_docling_pinned_ocr_and_comment_pass(tmp_path: Path) -> None:
    """Pinned OCR options and commented references in services/doc/app pass."""
    content = (
        "# Never use OcrAutoOptions or kind='auto' or ocr_options=None.\n"
        "from docling.datamodel.pipeline_options import TesseractCliOcrOptions\n"
        "opts = TesseractCliOcrOptions(lang=['jpn', 'eng'])\n"
    )
    _write_file(tmp_path, "services/doc/app/parsing.py", content)

    result = _run_policy_script("--root", str(tmp_path))

    assert result.returncode == 0


def test_exclusions_require_reasons() -> None:
    """Every configured exclusion must carry a non-empty reason, and blank reasons are rejected."""
    module = _load_policy_module()

    assert hasattr(module, "EXCLUDED_PATHS")
    assert hasattr(module, "validate_exclusions")

    for path_key, reason in module.EXCLUDED_PATHS.items():
        assert isinstance(reason, str)
        assert reason.strip(), f"Exclusion '{path_key}' must have a non-empty reason"

    assert module.validate_exclusions({}) == []
    assert module.validate_exclusions({"scripts/example.sh": "Reviewed exception"}) == []
    assert module.validate_exclusions({"scripts/example.sh": ""})
    assert module.validate_exclusions({"scripts/example.sh": "   "})


def test_mlx_serve_uses_granite_parser_without_prohibited_tokens() -> None:
    """scripts/mlx-serve.sh avoids prohibited tokens and remains executable."""
    content = MLX_SERVE_PATH.read_text(encoding="utf-8")

    assert "qwen3_coder" not in content
    assert "${MLX_TOOL_CALL_PARSER:-granite}" in content
    assert os.access(MLX_SERVE_PATH, os.X_OK)


def test_real_repository_passes_with_default_root() -> None:
    """Running check-origin-policy.py without --root passes on the real repository."""
    result = _run_policy_script()

    assert result.returncode == 0
    assert "OK [origin-policy]" in result.stdout


def test_empty_temp_root_passes(tmp_path: Path) -> None:
    """An empty temporary root directory exits 0."""
    result = _run_policy_script("--root", str(tmp_path))

    assert result.returncode == 0
    assert "OK [origin-policy]" in result.stdout


def test_missing_root_argument_value_fails() -> None:
    """Passing --root without a directory argument fails with a non-zero exit code."""
    result = _run_policy_script("--root")

    assert result.returncode != 0
