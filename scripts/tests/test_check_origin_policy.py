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


@pytest.fixture
def policy_root(tmp_path: Path) -> Path:
    """Return a root that holds every scan target and passes the policy."""
    for rel_path in MODEL_CONFIG_PATHS:
        _write_file(tmp_path, rel_path, "")
    _write_file(tmp_path, "services/api/uv.lock", "version = 1\n")
    return tmp_path


@pytest.mark.parametrize("rel_path", MODEL_CONFIG_PATHS)
def test_prohibited_token_in_each_config_file_fails(policy_root: Path, rel_path: str) -> None:
    """Every monitored config file rejects prohibited tokens on non-comment lines."""
    _write_file(policy_root, rel_path, "safe_line = true\nmodel = 'qwen-test'\n")

    result = _run_policy_script("--root", str(policy_root))

    assert result.returncode == 1
    assert f"{rel_path}:2:" in result.stderr
    assert "qwen" in result.stderr


@pytest.mark.parametrize("token", PROHIBITED_TOKENS_SAMPLE)
def test_each_prohibited_token_is_detected(policy_root: Path, token: str) -> None:
    """Each required prohibited origin token triggers a failure with file, line, and token."""
    _write_file(policy_root, ".env.example", f"LLM_PROFILE_FAST=ollama:{token}2.5:7b\n")

    result = _run_policy_script("--root", str(policy_root))

    assert result.returncode == 1
    assert ".env.example:1:" in result.stderr
    assert token in result.stderr


@pytest.mark.parametrize("mixed_case_token", ["Qwen", "DeepSeek", "KIMI"])
def test_prohibited_token_detection_is_case_insensitive(
    policy_root: Path,
    mixed_case_token: str,
) -> None:
    """Mixed-case prohibited tokens are caught on non-comment lines."""
    _write_file(
        policy_root, "docker-compose.yml", f"    image: example/{mixed_case_token}:latest\n"
    )

    result = _run_policy_script("--root", str(policy_root))

    assert result.returncode == 1
    assert "docker-compose.yml:1:" in result.stderr
    assert mixed_case_token.lower() in result.stderr


@pytest.mark.parametrize("rel_path", MODEL_CONFIG_PATHS)
def test_comment_lines_with_prohibited_tokens_are_exempt(policy_root: Path, rel_path: str) -> None:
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
    _write_file(policy_root, rel_path, content)

    result = _run_policy_script("--root", str(policy_root))

    assert result.returncode == 0


@pytest.mark.parametrize(
    "lock_rel", ["services/api/uv.lock", "services/doc/uv.lock", "services/extra/uv.lock"]
)
@pytest.mark.parametrize("pkg", PROHIBITED_OCR_PACKAGES)
def test_prohibited_ocr_package_in_any_service_lockfile_fails(
    policy_root: Path,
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
    _write_file(policy_root, lock_rel, lock_content)

    result = _run_policy_script("--root", str(policy_root))

    assert result.returncode == 1
    assert lock_rel in result.stderr
    assert pkg in result.stderr


def test_transitive_prohibited_ocr_package_in_lockfile_fails(policy_root: Path) -> None:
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
    _write_file(policy_root, "services/doc/uv.lock", lock_content)

    result = _run_policy_script("--root", str(policy_root))

    assert result.returncode == 1
    assert "services/doc/uv.lock" in result.stderr
    assert "rapidocr-onnxruntime" in result.stderr


def test_clean_lockfiles_pass(policy_root: Path) -> None:
    """Clean uv.lock files without prohibited OCR packages exit 0."""
    clean_lock = 'version = 1\n\n[[package]]\nname = "fastapi"\nversion = "0.170.1"\n'
    _write_file(policy_root, "services/api/uv.lock", clean_lock)
    _write_file(policy_root, "services/doc/uv.lock", clean_lock)
    _write_file(policy_root, "services/extra/uv.lock", clean_lock)

    result = _run_policy_script("--root", str(policy_root))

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
    policy_root: Path,
    rel_path: str,
    snippet: str,
) -> None:
    """Auto OCR options in services/doc/app/**/*.py fail the policy check."""
    _write_file(policy_root, rel_path, snippet)

    result = _run_policy_script("--root", str(policy_root))

    assert result.returncode == 1
    assert rel_path in result.stderr


def test_docling_pinned_ocr_and_comment_pass(policy_root: Path) -> None:
    """Pinned OCR options and commented references in services/doc/app pass."""
    content = (
        "# Never use OcrAutoOptions or kind='auto' or ocr_options=None.\n"
        "from docling.datamodel.pipeline_options import TesseractCliOcrOptions\n"
        "opts = TesseractCliOcrOptions(lang=['jpn', 'eng'])\n"
    )
    _write_file(policy_root, "services/doc/app/parsing.py", content)

    result = _run_policy_script("--root", str(policy_root))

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


def _run_mlx_serve_with_stubs(
    tmp_path: Path,
    args: list[str],
    env_overrides: dict[str, str],
) -> tuple[subprocess.CompletedProcess[str], Path]:
    """Run scripts/mlx-serve.sh with stubbed uname, sw_vers, and uvx binaries."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    uvx_log = tmp_path / "uvx.log"

    uname_stub = bin_dir / "uname"
    uname_stub.write_text(
        '#!/usr/bin/env bash\ncase "${1:-}" in -s) echo Darwin;; -m) echo arm64;; esac\n',
        encoding="utf-8",
    )
    uname_stub.chmod(0o755)

    sw_vers_stub = bin_dir / "sw_vers"
    sw_vers_stub.write_text("#!/usr/bin/env bash\necho 15.4\n", encoding="utf-8")
    sw_vers_stub.chmod(0o755)

    uvx_stub = bin_dir / "uvx"
    uvx_stub.write_text(
        f'#!/usr/bin/env bash\nprintf "%s\\n" "$*" > "{uvx_log}"\nexit 0\n',
        encoding="utf-8",
    )
    uvx_stub.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
    env.pop("MLX_MODEL_NAME", None)
    env.pop("LLM_PROFILE_FAST", None)
    env.update(env_overrides)

    result = subprocess.run(
        ["/usr/bin/env", "bash", str(MLX_SERVE_PATH), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    return result, uvx_log


@pytest.mark.parametrize("server", ["mlx-lm", "vllm-mlx"])
@pytest.mark.parametrize(
    "bad_model",
    [
        "qwen/Qwen2.5-7B-Instruct",
        "deepseek-ai/DeepSeek-R1-Distill",
        "not-in-allowlist/custom-model-1b",
    ],
)
def test_mlx_serve_rejects_prohibited_or_unlisted_model_env(
    tmp_path: Path,
    server: str,
    bad_model: str,
) -> None:
    """mlx-serve.sh must reject prohibited or non-allowlisted MLX_MODEL_NAME before calling uvx."""
    result, uvx_log = _run_mlx_serve_with_stubs(
        tmp_path,
        [server],
        {"MLX_MODEL_NAME": bad_model},
    )

    assert result.returncode != 0
    assert not uvx_log.exists()


@pytest.mark.parametrize("server", ["mlx-lm", "vllm-mlx"])
@pytest.mark.parametrize(
    "positional_arg",
    [
        "qwen/Qwen2.5-7B-Instruct",
        "ibm-granite/granite-4.2-8b-q4-mlx",
    ],
)
def test_mlx_serve_rejects_positional_model_override(
    tmp_path: Path,
    server: str,
    positional_arg: str,
) -> None:
    """mlx-serve.sh must not accept any positional model overrides."""
    result, uvx_log = _run_mlx_serve_with_stubs(
        tmp_path,
        [server, positional_arg],
        {"MLX_MODEL_NAME": "ibm-granite/granite-4.2-8b-q4-mlx"},
    )

    assert result.returncode != 0
    assert not uvx_log.exists()


@pytest.mark.parametrize(
    "env_overrides",
    [
        {"MLX_MODEL_NAME": "   "},
        {"LLM_PROFILE_FAST": "mlx:"},
        {"LLM_PROFILE_FAST": "mlx:qwen/Qwen2.5-7B-Instruct"},
    ],
)
def test_mlx_serve_rejects_blank_or_prohibited_profile_env(
    tmp_path: Path,
    env_overrides: dict[str, str],
) -> None:
    """mlx-serve.sh must reject whitespace-only MLX_MODEL_NAME or invalid mlx:* profiles."""
    result, uvx_log = _run_mlx_serve_with_stubs(
        tmp_path,
        ["mlx-lm"],
        env_overrides,
    )

    assert result.returncode != 0
    assert not uvx_log.exists()


@pytest.mark.parametrize(
    "extra_args",
    [
        ["--model", "qwen/Qwen2.5-7B-Instruct"],
        ["--model=qwen/Qwen2.5-7B-Instruct"],
        ["--mode", "qwen/Qwen2.5-7B-Instruct"],
        ["--draft-model", "qwen/Qwen2.5-7B-Instruct"],
        ["--host", "0.0.0.0"],  # noqa: S104 - asserts that the override is refused
        ["--trust-remote-code"],
    ],
)
def test_mlx_serve_rejects_extra_arguments(tmp_path: Path, extra_args: list[str]) -> None:
    """mlx-serve.sh must refuse server flags, which could replace the model or the loopback host."""
    result, uvx_log = _run_mlx_serve_with_stubs(
        tmp_path,
        ["mlx-lm", *extra_args],
        {"MLX_MODEL_NAME": "ibm-granite/granite-4.2-8b-q4-mlx"},
    )

    assert result.returncode != 0
    assert not uvx_log.exists()


def test_mlx_serve_fails_when_no_mlx_model_configured(tmp_path: Path) -> None:
    """mlx-serve.sh must fail instead of falling back to a hardcoded model literal."""
    result, uvx_log = _run_mlx_serve_with_stubs(
        tmp_path,
        ["mlx-lm"],
        {"LLM_PROFILE_FAST": "ollama:granite4.2:8b"},
    )

    assert result.returncode != 0
    assert not uvx_log.exists()


@pytest.mark.parametrize(
    ("server", "expected_fragment"),
    [
        ("mlx-lm", "--model ibm-granite/granite-4.2-8b-q4-mlx"),
        ("vllm-mlx", "serve ibm-granite/granite-4.2-8b-q4-mlx"),
    ],
)
def test_mlx_serve_accepts_allowlisted_mlx_model_name(
    tmp_path: Path,
    server: str,
    expected_fragment: str,
) -> None:
    """Allowlisted MLX_MODEL_NAME passes validation and invokes uvx with that model."""
    result, uvx_log = _run_mlx_serve_with_stubs(
        tmp_path,
        [server],
        {"MLX_MODEL_NAME": "ibm-granite/granite-4.2-8b-q4-mlx"},
    )

    assert result.returncode == 0, result.stderr
    assert uvx_log.exists()
    assert expected_fragment in uvx_log.read_text(encoding="utf-8")


def test_mlx_serve_derives_allowlisted_model_from_llm_profile_fast(tmp_path: Path) -> None:
    """When MLX_MODEL_NAME is unset, an allowlisted mlx:* LLM_PROFILE_FAST is accepted."""
    result, uvx_log = _run_mlx_serve_with_stubs(
        tmp_path,
        ["mlx-lm"],
        {"LLM_PROFILE_FAST": "mlx:ibm-granite/granite-4.2-8b-q4-mlx"},
    )

    assert result.returncode == 0, result.stderr
    assert uvx_log.exists()
    assert "--model ibm-granite/granite-4.2-8b-q4-mlx" in uvx_log.read_text(encoding="utf-8")


def test_real_repository_passes_with_default_root() -> None:
    """Running check-origin-policy.py without --root passes on the real repository."""
    result = _run_policy_script()

    assert result.returncode == 0
    assert "OK [origin-policy]" in result.stdout


def test_complete_clean_root_passes(policy_root: Path) -> None:
    """The fixture itself is clean, so the failures above come from the injected violation."""
    result = _run_policy_script("--root", str(policy_root))

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("rel_path", [*MODEL_CONFIG_PATHS, "services/api/uv.lock"])
def test_missing_scan_target_fails(policy_root: Path, rel_path: str) -> None:
    """Moving or renaming a scan target fails instead of silently skipping it."""
    (policy_root / rel_path).unlink()

    result = _run_policy_script("--root", str(policy_root))

    assert result.returncode == 1
    assert rel_path.replace("services/api/uv.lock", "services/*/uv.lock") in result.stderr


def test_missing_root_argument_value_fails() -> None:
    """Passing --root without a directory argument fails with a non-zero exit code."""
    result = _run_policy_script("--root")

    assert result.returncode != 0
