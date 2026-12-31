"""Tests for local runtime infrastructure, compose limits, .env.example, and MLX script."""
# ruff: noqa: S101, S104, S603, S607

from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _parse_mem_limit_mib(raw: str) -> float:
    text = raw.strip().lower()
    if text.endswith("m"):
        return float(text[:-1])
    if text.endswith("g"):
        return float(text[:-1]) * 1024.0
    msg = f"Unsupported mem_limit unit: {raw}"
    raise ValueError(msg)


def _load_dotenv_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, sep, val = stripped.partition("=")
        if sep:
            values[key.strip()] = val.strip()
    return values


def test_docker_compose_has_inngest_loopback_ports_and_memory_budget() -> None:
    """Verify compose defines inngest, loopback-only ports, and total memory budget."""
    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]

    for expected in ("postgres", "valkey", "azurite", "inngest"):
        assert expected in services, f"Missing service {expected}"

    inngest = services["inngest"]
    assert inngest["image"] == "inngest/inngest:v1.60.0"
    assert inngest["command"] == ["inngest", "dev", "--no-discovery"]
    assert "127.0.0.1:8288:8288" in inngest["ports"]
    assert "127.0.0.1:8289:8289" in inngest["ports"]
    # The Dev Server calls inn.gs unless told not to; nothing may leave the machine.
    assert inngest["environment"]["DO_NOT_TRACK"] == "1"

    expected_limits = {
        "postgres": 512.0,
        "valkey": 256.0,
        "azurite": 320.0,
        "inngest": 256.0,
    }
    total_mib = 0.0
    for name, expected_mib in expected_limits.items():
        svc = services[name]
        mib = _parse_mem_limit_mib(str(svc["mem_limit"]))
        assert mib == expected_mib, f"{name} mem_limit expected {expected_mib}m, got {mib}m"
        total_mib += mib
        for port in svc.get("ports", []):
            assert str(port).startswith("127.0.0.1:"), (
                f"{name} port must bind to 127.0.0.1 only: {port}"
            )

    assert total_mib <= 1344.0, f"Total mem_limit {total_mib} MiB exceeds 1344 MiB"


def test_env_example_has_required_keys_placeholders_only_and_loads_settings() -> None:
    """Verify .env.example has required keys, placeholder values, and loads both settings."""
    env_path = REPO_ROOT / ".env.example"
    raw_text = env_path.read_text(encoding="utf-8")
    values = _load_dotenv_file(env_path)

    expected_pairs = {
        "ACCESS_GUARD": "dev_headers",
        "EMBEDDING_BACKEND": "hf_local",
        "OLLAMA_MAX_LOADED_MODELS": "1",
        "INNGEST_DEV": "1",
        "INNGEST_BASE_URL": "http://127.0.0.1:8288",
        "BLOB_CONTAINER": "documents",
        "OLLAMA_NO_CLOUD": "1",
    }
    for key, expected in expected_pairs.items():
        assert values.get(key) == expected, f".env.example {key} expected {expected!r}"
    assert values.get("EMBEDDING_MODEL"), ".env.example must define EMBEDDING_MODEL"

    # No real-looking secret values (exclude known non-secret identifiers like model repo paths)
    assert "sk-" not in raw_text
    assert "AKIA" not in raw_text
    non_secret_keys = {
        "EMBEDDING_MODEL",
        "AZURE_STORAGE_CONNECTION_STRING",
        "DATABASE_URL",
    }
    for key, val in values.items():
        if key in non_secret_keys:
            continue
        assert not re.fullmatch(r"[A-Za-z0-9+/=_-]{41,}", val), (
            f".env.example value for {key} looks like a long random secret"
        )

    # Cloud credential keys must be commented out
    for cloud_key in (
        "AZURE_OPENAI_API_KEY",
        "AZURE_OPENAI_ENDPOINT",
        "ANTHROPIC_API_KEY",
    ):
        assert cloud_key not in values, f"{cloud_key} must stay commented out in .env.example"

    # Load into both Settings and DocSettings in subprocesses to keep env clean
    api_dir = REPO_ROOT / "services" / "api"
    api_python = api_dir / ".venv" / "bin" / "python"
    api_env = os.environ.copy()
    api_env.update(values)
    api_res = subprocess.run(
        [
            str(api_python),
            "-c",
            "from app.config.settings import Settings; Settings()",
        ],
        cwd=api_dir,
        env=api_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert api_res.returncode == 0, f"Settings() failed: {api_res.stderr}"

    doc_dir = REPO_ROOT / "services" / "doc"
    doc_python = doc_dir / ".venv" / "bin" / "python"
    doc_env = os.environ.copy()
    doc_env.update(values)
    doc_res = subprocess.run(
        [
            str(doc_python),
            "-c",
            "from app.config import DocSettings; DocSettings()",
        ],
        cwd=doc_dir,
        env=doc_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert doc_res.returncode == 0, f"DocSettings() failed: {doc_res.stderr}"


def test_gitleaks_toml_allowlist_is_scoped_and_documented() -> None:
    """Verify .gitleaks.toml allowlists only placeholder files with reason comments."""
    lines = (REPO_ROOT / ".gitleaks.toml").read_text(encoding="utf-8").splitlines()
    allowlist_paths = [
        line.strip().strip(",")
        for line in lines
        if line.strip().startswith("'") and line.strip().endswith("',")
    ]
    assert allowlist_paths == [r"'^\.env\.example$'", r"'^docker-compose\.yml$'"]

    for idx, line in enumerate(lines):
        if line.strip().startswith("'"):
            assert idx > 0
            assert lines[idx - 1].strip().startswith("# Reason:"), (
                f"Missing '# Reason:' comment above allowlist entry: {line}"
            )


def _write_stub(bin_dir: Path, name: str, body: str) -> None:
    target = bin_dir / name
    target.write_text(f"#!/usr/bin/env bash\n{body}\n", encoding="utf-8")
    target.chmod(target.stat().st_mode | stat.S_IXUSR)


@pytest.mark.parametrize(
    ("uname_m", "macos_version", "expected_snippet"),
    [
        ("x86_64", "15.2", "Apple Silicon"),
        ("arm64", "14.7", "macOS 15"),
    ],
)
def test_mlx_serve_rejects_unsupported_host_without_calling_uvx(
    tmp_path: Path,
    uname_m: str,
    macos_version: str,
    expected_snippet: str,
) -> None:
    """Verify mlx-serve.sh rejects non-Apple-Silicon and pre-macOS-15 hosts."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    marker = tmp_path / "uvx-called"

    _write_stub(
        bin_dir,
        "uname",
        f'if [ "${{1:-}}" = "-s" ]; then echo Darwin; else echo {uname_m}; fi',
    )
    _write_stub(bin_dir, "sw_vers", f"echo {macos_version}")
    _write_stub(bin_dir, "uvx", f'touch "{marker}"; exit 99')

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
    env["MLX_MODEL_NAME"] = "ibm-granite/granite-4.2-8b-q4-mlx"

    result = subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "mlx-serve.sh"), "mlx-lm"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert expected_snippet in result.stderr
    assert not marker.exists(), "uvx must not be called on unsupported host"


def test_mlx_serve_binds_loopback_only_and_not_in_uv_lock() -> None:
    """Verify mlx-serve.sh binds to 127.0.0.1 only and MLX is absent from uv.lock."""
    script = (REPO_ROOT / "scripts" / "mlx-serve.sh").read_text(encoding="utf-8")
    assert "0.0.0.0" not in script
    assert "--host 127.0.0.1" in script

    for lock_path in (
        REPO_ROOT / "services" / "api" / "uv.lock",
        REPO_ROOT / "services" / "doc" / "uv.lock",
    ):
        lock_text = lock_path.read_text(encoding="utf-8")
        assert 'name = "mlx-lm"' not in lock_text
        assert 'name = "vllm-mlx"' not in lock_text


def test_azurite_telemetry_is_disabled() -> None:
    """Azurite reports usage to Microsoft unless told not to."""
    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    assert "--disableTelemetry" in compose["services"]["azurite"]["command"]
