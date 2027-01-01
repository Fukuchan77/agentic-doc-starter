"""Hermetic tests for manual test preflight and runner scripts."""
# ruff: noqa: S101

from __future__ import annotations

import importlib.util
import os
import re
import stat
import subprocess
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from collections.abc import Mapping

REPO_ROOT = Path(__file__).resolve().parents[2]
PREFLIGHT_SCRIPT = REPO_ROOT / "scripts" / "manual" / "preflight.sh"
RUN_SCRIPT = REPO_ROOT / "scripts" / "manual" / "run.sh"

MACOS_VM_STAT_OK = """\
Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                              400000.
Pages active:                            200000.
Pages inactive:                          200000.
Pages speculative:                        10000.
Pages throttled:                              0.
Pages wired down:                        100000.
Pages purgeable:                          50000.
"""

MACOS_VM_STAT_LOW = """\
Mach Virtual Memory Statistics: (page size of 4096 bytes)
Pages free:                                1000.
Pages active:                            500000.
Pages inactive:                            1000.
Pages speculative:                            0.
Pages wired down:                        200000.
Pages purgeable:                              0.
"""

LINUX_MEMINFO_OK = """\
MemTotal:       16384000 kB
MemFree:         4096000 kB
MemAvailable:    8192000 kB
Buffers:          512000 kB
Cached:          3584000 kB
"""

LINUX_MEMINFO_LOW = """\
MemTotal:       16384000 kB
MemFree:          100000 kB
MemAvailable:     512000 kB
Buffers:           50000 kB
Cached:           362000 kB
"""


def _write_executable(path: Path, content: str) -> None:
    """Create an executable script file."""
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _make_stub_env(
    tmp_path: Path,
    *,
    os_name: str = "Darwin",
    arch: str = "arm64",
    macos_version: str = "15.2",
    vm_stat_output: str = MACOS_VM_STAT_OK,
    meminfo_output: str = LINUX_MEMINFO_OK,
    curl_script: str = "exit 1",
    docker_output: str = "azurite\ninngest\n",
    playwright_installed: bool = True,
    uv_script: str = "exit 0",
    pnpm_script: str = "exit 0",
    extra_env: Mapping[str, str] | None = None,
) -> tuple[dict[str, str], Path]:
    """Create an isolated PATH with stubbed binaries and return (env, log_dir)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    _write_executable(
        bin_dir / "uname",
        f"""#!/usr/bin/env bash
case "${{1:-}}" in
  -s) echo "{os_name}" ;;
  -m) echo "{arch}" ;;
  -r) echo "24.2.0" ;;
  *) echo "{os_name}" ;;
esac
""",
    )
    _write_executable(
        bin_dir / "sw_vers",
        f"""#!/usr/bin/env bash
echo "{macos_version}"
""",
    )
    _write_executable(
        bin_dir / "vm_stat",
        f"""#!/usr/bin/env bash
cat <<'EOF'
{vm_stat_output}
EOF
""",
    )
    _write_executable(
        bin_dir / "curl",
        f"""#!/usr/bin/env bash
{curl_script}
""",
    )
    _write_executable(
        bin_dir / "docker",
        f"""#!/usr/bin/env bash
cat <<'EOF'
{docker_output}
EOF
""",
    )
    _write_executable(
        bin_dir / "uv",
        f"""#!/usr/bin/env bash
printf '%s\\n' "$*" >> "{log_dir / "uv.log"}"
printf 'MANUAL_LLM_BACKEND=%s\\n' "${{MANUAL_LLM_BACKEND:-}}" >> "{log_dir / "uv_env.log"}"
{uv_script}
""",
    )
    _write_executable(
        bin_dir / "pnpm",
        f"""#!/usr/bin/env bash
printf '%s\\n' "$*" >> "{log_dir / "pnpm.log"}"
{pnpm_script}
""",
    )

    meminfo_path = tmp_path / "meminfo"
    meminfo_path.write_text(meminfo_output, encoding="utf-8")

    pw_dir = tmp_path / "ms-playwright"
    pw_dir.mkdir(exist_ok=True)
    if playwright_installed:
        (pw_dir / "chromium-1234").mkdir(exist_ok=True)

    results_dir = tmp_path / "manual-results"

    base_path = os.environ.get("PATH", "/usr/bin:/bin")
    env: dict[str, str] = {
        "PATH": f"{bin_dir}:{base_path}",
        "HOME": str(tmp_path),
        "MEMINFO_PATH": str(meminfo_path),
        "PLAYWRIGHT_BROWSERS_PATH": str(pw_dir),
        "MANUAL_RESULTS_DIR": str(results_dir),
        "LOCAL_RAM_PROFILE": "16gb",
        "LLM_PROFILE_FAST": "ollama:granite4.2:8b",
        "MLX_MODEL_NAME": "ibm-granite/granite-4.2-8b-q4-mlx",
        "OLLAMA_BASE_URL": "http://127.0.0.1:11434/v1",
        "MLX_BASE_URL": "http://127.0.0.1:8080/v1",
        "AGENT_API_BASE_URL": "http://127.0.0.1:8000",
        "DOC_SERVICE_BASE_URL": "http://127.0.0.1:8001",
        "WEB_BASE_URL": "http://127.0.0.1:3000",
        "INNGEST_BASE_URL": "http://127.0.0.1:8288",
    }
    if extra_env:
        env.update(extra_env)
    return env, log_dir


def _run_script(
    script: Path, args: list[str], env: Mapping[str, str]
) -> subprocess.CompletedProcess[str]:
    """Execute a bash script with the given arguments and environment."""
    return subprocess.run(  # noqa: S603
        ["/usr/bin/env", "bash", str(script), *args],
        env=dict(env),
        capture_output=True,
        text=True,
        check=False,
    )


def _ollama_all_ok_curl() -> str:
    """Return curl stub body where Ollama is up with model and MLX is stopped."""
    return """\
url="${@: -1}"
case "$url" in
  *11434/v1/models*)
    echo '{"object":"list","data":[{"id":"granite4.2:8b"}]}'
    exit 0
    ;;
  *8080/v1/models*)
    exit 7
    ;;
  *)
    exit 1
    ;;
esac
"""


def _mlx_all_ok_curl() -> str:
    """Return curl stub body where MLX answers and Ollama has 0 loaded models.

    The model list is empty because mlx-lm leaves out models whose weights are one file.
    """
    return """\
url="${@: -1}"
case "$url" in
  *8080/v1/models*)
    echo '{"object":"list","data":[]}'
    exit 0
    ;;
  *8080/v1/chat/completions*)
    echo '{"object":"chat.completion","choices":[{"index":0}]}'
    exit 0
    ;;
  *11434/api/ps*)
    echo '{"models":[]}'
    exit 0
    ;;
  *)
    exit 1
    ;;
esac
"""


def _e2e_all_ok_curl() -> str:
    """Return curl stub body where all services and Inngest worker are healthy."""
    return """\
url="${@: -1}"
case "$url" in
  *8000/health*|*8001/health*)
    echo '{"status":"ok"}'
    exit 0
    ;;
  *3000*)
    echo '<html>ok</html>'
    exit 0
    ;;
  *8288*)
    echo '{"data":{"functions":[{"slug":"document-review-workflow"}]}}'
    exit 0
    ;;
  *11434/v1/models*)
    echo '{"object":"list","data":[{"id":"granite4.2:8b"}]}'
    exit 0
    ;;
  *)
    exit 1
    ;;
esac
"""


def test_preflight_rejects_missing_and_invalid_target(tmp_path: Path) -> None:
    """Preflight exits non-zero with usage error when target is missing or invalid."""
    env, _ = _make_stub_env(tmp_path)

    res_missing = _run_script(PREFLIGHT_SCRIPT, [], env)
    assert res_missing.returncode == 2
    assert "Usage:" in res_missing.stderr

    res_invalid = _run_script(PREFLIGHT_SCRIPT, ["unknown"], env)
    assert res_invalid.returncode == 2
    assert "unknown" in res_invalid.stderr


def test_preflight_ollama_all_ok_one_line_per_check(tmp_path: Path) -> None:
    """Preflight for ollama exits 0 and emits one OK line per check."""
    env, _ = _make_stub_env(tmp_path, curl_script=_ollama_all_ok_curl())

    res = _run_script(PREFLIGHT_SCRIPT, ["ollama"], env)

    assert res.returncode == 0, res.stdout + res.stderr
    lines = [line for line in res.stdout.splitlines() if line.strip()]
    assert len(lines) >= 4
    assert all(line.startswith("OK ") for line in lines), lines
    assert any("ollama_backend" in line for line in lines)
    assert any("ollama_model" in line for line in lines)
    assert any("free_memory" in line for line in lines)
    assert any("mlx_stopped" in line for line in lines)


def test_preflight_ollama_missing_backend_and_model_exits_3(tmp_path: Path) -> None:
    """Preflight exits 3 and lists MISSING items with remediation commands."""
    env, _ = _make_stub_env(tmp_path, curl_script="exit 7")

    res = _run_script(PREFLIGHT_SCRIPT, ["ollama"], env)

    assert res.returncode == 3
    lines = [line for line in res.stdout.splitlines() if line.strip()]
    missing_lines = [line for line in lines if line.startswith("MISSING ")]
    assert len(missing_lines) >= 2
    for line in missing_lines:
        assert " -> " in line, line
    assert any("ollama_backend" in line for line in missing_lines)
    assert any("ollama_model" in line for line in missing_lines)


def test_preflight_memory_checks_macos_and_linux_and_unparseable(tmp_path: Path) -> None:
    """Free memory check supports macOS vm_stat, Linux /proc/meminfo, and rejects unparseable output."""
    # macOS low memory
    env_mac_low, _ = _make_stub_env(
        tmp_path / "mac_low",
        os_name="Darwin",
        vm_stat_output=MACOS_VM_STAT_LOW,
        curl_script=_ollama_all_ok_curl(),
    )
    res_mac_low = _run_script(PREFLIGHT_SCRIPT, ["ollama"], env_mac_low)
    assert res_mac_low.returncode == 3
    assert any(
        line.startswith("MISSING free_memory -> ") for line in res_mac_low.stdout.splitlines()
    )

    # Linux OK memory
    env_linux_ok, _ = _make_stub_env(
        tmp_path / "linux_ok",
        os_name="Linux",
        arch="x86_64",
        meminfo_output=LINUX_MEMINFO_OK,
        curl_script=_ollama_all_ok_curl(),
    )
    res_linux_ok = _run_script(PREFLIGHT_SCRIPT, ["ollama"], env_linux_ok)
    assert res_linux_ok.returncode == 0, res_linux_ok.stdout + res_linux_ok.stderr
    assert any(line.startswith("OK free_memory") for line in res_linux_ok.stdout.splitlines())

    # Linux low memory
    env_linux_low, _ = _make_stub_env(
        tmp_path / "linux_low",
        os_name="Linux",
        arch="x86_64",
        meminfo_output=LINUX_MEMINFO_LOW,
        curl_script=_ollama_all_ok_curl(),
    )
    res_linux_low = _run_script(PREFLIGHT_SCRIPT, ["ollama"], env_linux_low)
    assert res_linux_low.returncode == 3
    assert any(
        line.startswith("MISSING free_memory -> ") for line in res_linux_low.stdout.splitlines()
    )

    # Unparseable vm_stat
    env_bad_mac, _ = _make_stub_env(
        tmp_path / "bad_mac",
        os_name="Darwin",
        vm_stat_output="garbled output without pages",
        curl_script=_ollama_all_ok_curl(),
    )
    res_bad_mac = _run_script(PREFLIGHT_SCRIPT, ["ollama"], env_bad_mac)
    assert res_bad_mac.returncode == 3
    assert any(
        line.startswith("MISSING free_memory -> ") for line in res_bad_mac.stdout.splitlines()
    )

    # Unparseable /proc/meminfo
    env_bad_linux, _ = _make_stub_env(
        tmp_path / "bad_linux",
        os_name="Linux",
        arch="x86_64",
        meminfo_output="not valid meminfo",
        curl_script=_ollama_all_ok_curl(),
    )
    res_bad_linux = _run_script(PREFLIGHT_SCRIPT, ["ollama"], env_bad_linux)
    assert res_bad_linux.returncode == 3
    assert any(
        line.startswith("MISSING free_memory -> ") for line in res_bad_linux.stdout.splitlines()
    )


def test_preflight_16gb_mutual_exclusion_and_24gb_coexistence(tmp_path: Path) -> None:
    """16gb rejects concurrent Ollama and MLX; 24gb allows coexistence."""
    both_running_curl = """\
url="${@: -1}"
case "$url" in
  *11434/v1/models*)
    echo '{"object":"list","data":[{"id":"granite4.2:8b"}]}'
    exit 0
    ;;
  *11434/api/ps*)
    echo '{"models":[{"name":"granite4.2:8b"}]}'
    exit 0
    ;;
  *8080/v1/models*)
    echo '{"object":"list","data":[]}'
    exit 0
    ;;
  *8080/v1/chat/completions*)
    echo '{"object":"chat.completion","choices":[{"index":0}]}'
    exit 0
    ;;
  *)
    exit 1
    ;;
esac
"""
    # 16gb: ollama fails when MLX is serving
    env_16_ollama, _ = _make_stub_env(
        tmp_path / "16_ollama",
        curl_script=both_running_curl,
        extra_env={"LOCAL_RAM_PROFILE": "16gb"},
    )
    res_16_ollama = _run_script(PREFLIGHT_SCRIPT, ["ollama"], env_16_ollama)
    assert res_16_ollama.returncode == 3
    assert any(
        line.startswith("MISSING mlx_stopped -> ") for line in res_16_ollama.stdout.splitlines()
    )

    # 16gb: mlx fails when Ollama has loaded models
    env_16_mlx, _ = _make_stub_env(
        tmp_path / "16_mlx",
        curl_script=both_running_curl,
        extra_env={"LOCAL_RAM_PROFILE": "16gb"},
    )
    res_16_mlx = _run_script(PREFLIGHT_SCRIPT, ["mlx"], env_16_mlx)
    assert res_16_mlx.returncode == 3
    assert any(
        line.startswith("MISSING ollama_stopped -> ") for line in res_16_mlx.stdout.splitlines()
    )

    # 24gb: both targets allow coexistence
    env_24, _ = _make_stub_env(
        tmp_path / "24_both",
        curl_script=both_running_curl,
        extra_env={"LOCAL_RAM_PROFILE": "24gb"},
    )
    res_24_ollama = _run_script(PREFLIGHT_SCRIPT, ["ollama"], env_24)
    assert res_24_ollama.returncode == 0, res_24_ollama.stdout + res_24_ollama.stderr

    res_24_mlx = _run_script(PREFLIGHT_SCRIPT, ["mlx"], env_24)
    assert res_24_mlx.returncode == 0, res_24_mlx.stdout + res_24_mlx.stderr


def test_preflight_mlx_apple_silicon_and_macos_15_checks(tmp_path: Path) -> None:
    """MLX requires Apple Silicon and macOS 15+; Linux reports apple_silicon as MISSING."""
    # All OK on Apple Silicon + macOS 15
    env_ok, _ = _make_stub_env(
        tmp_path / "mlx_ok",
        os_name="Darwin",
        arch="arm64",
        macos_version="15.3",
        curl_script=_mlx_all_ok_curl(),
    )
    res_ok = _run_script(PREFLIGHT_SCRIPT, ["mlx"], env_ok)
    assert res_ok.returncode == 0, res_ok.stdout + res_ok.stderr
    assert any(line.startswith("OK apple_silicon") for line in res_ok.stdout.splitlines())
    assert any(line.startswith("OK macos_version") for line in res_ok.stdout.splitlines())

    # On Linux, apple_silicon is MISSING
    env_linux, _ = _make_stub_env(
        tmp_path / "mlx_linux",
        os_name="Linux",
        arch="x86_64",
        curl_script=_mlx_all_ok_curl(),
    )
    res_linux = _run_script(PREFLIGHT_SCRIPT, ["mlx"], env_linux)
    assert res_linux.returncode == 3
    assert any(
        line.startswith("MISSING apple_silicon -> ") for line in res_linux.stdout.splitlines()
    )

    # On macOS 14, macos_version is MISSING
    env_old_mac, _ = _make_stub_env(
        tmp_path / "mlx_old_mac",
        os_name="Darwin",
        arch="arm64",
        macos_version="14.7",
        curl_script=_mlx_all_ok_curl(),
    )
    res_old_mac = _run_script(PREFLIGHT_SCRIPT, ["mlx"], env_old_mac)
    assert res_old_mac.returncode == 3
    assert any(
        line.startswith("MISSING macos_version -> ") for line in res_old_mac.stdout.splitlines()
    )


def test_preflight_mlx_model_check_asks_the_model_for_a_completion(tmp_path: Path) -> None:
    """Only a completion proves the model; a name outside the allowlist is never sent."""
    log_requests = 'printf "%s\\n" "$*" >> "$HOME/curl.log"\n'
    listed_but_failing = """\
url="${@: -1}"
case "$url" in
  *8080/v1/models*) echo '{"data":[{"id":"ibm-granite/granite-4.2-8b-q4-mlx"}]}' ;;
  *11434/api/ps*) echo '{"models":[]}' ;;
  *) exit 22 ;;
esac
"""
    allowed = "ibm-granite/granite-4.2-8b-q4-mlx"
    cases = [
        ("answers", _mlx_all_ok_curl(), allowed, 0, True),
        ("fails", listed_but_failing, allowed, 3, True),
        ("not_allowed", _mlx_all_ok_curl(), "example/not-allowed", 3, False),
    ]
    for name, curl, model, code, probed in cases:
        env, _ = _make_stub_env(
            tmp_path / name,
            curl_script=log_requests + curl,
            extra_env={"MLX_MODEL_NAME": model},
        )
        res = _run_script(PREFLIGHT_SCRIPT, ["mlx"], env)
        assert res.returncode == code, name + res.stdout + res.stderr
        prefix = "OK mlx_model (" if code == 0 else "MISSING mlx_model -> "
        assert any(line.startswith(prefix) for line in res.stdout.splitlines()), name
        requests = (tmp_path / name / "curl.log").read_text(encoding="utf-8")
        assert ("/chat/completions" in requests) is probed, name


def test_preflight_e2e_and_nfr_checks(tmp_path: Path) -> None:
    """Preflight checks infra containers, service health, worker registration, and Playwright."""
    env_ok, _ = _make_stub_env(tmp_path / "e2e_ok", curl_script=_e2e_all_ok_curl())

    res_e2e_ok = _run_script(PREFLIGHT_SCRIPT, ["e2e"], env_ok)
    assert res_e2e_ok.returncode == 0, res_e2e_ok.stdout + res_e2e_ok.stderr
    for item in (
        "infra_azurite",
        "infra_inngest",
        "api_health",
        "doc_health",
        "web_health",
        "worker_registered",
        "playwright_browser",
        "free_memory",
    ):
        assert any(line.startswith(f"OK {item}") for line in res_e2e_ok.stdout.splitlines()), item

    res_nfr_ok = _run_script(PREFLIGHT_SCRIPT, ["nfr"], env_ok)
    assert res_nfr_ok.returncode == 0, res_nfr_ok.stdout + res_nfr_ok.stderr

    # Missing infra, services, worker, and Playwright
    env_missing, _ = _make_stub_env(
        tmp_path / "e2e_missing",
        curl_script="exit 7",
        docker_output="",
        playwright_installed=False,
    )
    res_e2e_missing = _run_script(PREFLIGHT_SCRIPT, ["e2e"], env_missing)
    assert res_e2e_missing.returncode == 3
    lines = res_e2e_missing.stdout.splitlines()
    for item in (
        "infra_azurite",
        "infra_inngest",
        "api_health",
        "doc_health",
        "web_health",
        "worker_registered",
        "playwright_browser",
    ):
        assert any(line.startswith(f"MISSING {item} -> ") for line in lines), (item, lines)


def test_run_rejects_invalid_target(tmp_path: Path) -> None:
    """Runner exits 2 on invalid or missing target without writing a result file."""
    env, _ = _make_stub_env(tmp_path)

    res_missing = _run_script(RUN_SCRIPT, [], env)
    assert res_missing.returncode == 2
    assert "Usage:" in res_missing.stderr

    res = _run_script(RUN_SCRIPT, ["bogus"], env)
    assert res.returncode == 2
    assert not (tmp_path / "manual-results").exists()


def test_run_missing_prereqs_writes_not_run_without_pass_and_skips_execution(
    tmp_path: Path,
) -> None:
    """When preflight exits 3, run.sh does not run tests and writes NOT_RUN with no PASS."""
    nested_results = tmp_path / "nested" / "manual-results"
    env, log_dir = _make_stub_env(
        tmp_path,
        curl_script="exit 7",
        extra_env={"MANUAL_RESULTS_DIR": str(nested_results)},
    )

    res = _run_script(RUN_SCRIPT, ["ollama"], env)

    assert res.returncode == 3
    assert not (log_dir / "uv.log").exists()
    result_files = list(nested_results.glob("*-ollama.md"))
    assert len(result_files) == 1
    assert re.fullmatch(r"\d{8}T\d{6}Z-ollama\.md", result_files[0].name)

    content = result_files[0].read_text(encoding="utf-8")
    assert "NOT_RUN" in content
    assert "PASS" not in content
    assert "ollama_backend" in content
    assert "ollama serve" in content
    # Environment metadata must be present
    assert "Timestamp:" in content
    assert "Model:" in content
    assert "OS:" in content
    assert "Memory:" in content


def test_run_ollama_and_mlx_pass_invoke_pytest_with_no_cov(tmp_path: Path) -> None:
    """When preflight passes, ollama and mlx run pytest manual_tests --no-cov and record PASS."""
    # Ollama pass
    env_ollama, log_ollama = _make_stub_env(
        tmp_path / "ollama_pass",
        curl_script=_ollama_all_ok_curl(),
        uv_script="echo '2 passed in 0.5s'; exit 0",
    )
    res_ollama = _run_script(RUN_SCRIPT, ["ollama"], env_ollama)
    assert res_ollama.returncode == 0, res_ollama.stdout + res_ollama.stderr

    uv_args = (log_ollama / "uv.log").read_text(encoding="utf-8")
    assert "pytest manual_tests --no-cov" in uv_args
    assert "services/api" in uv_args
    assert "MANUAL_LLM_BACKEND=ollama" in (log_ollama / "uv_env.log").read_text(encoding="utf-8")

    result_files = list((tmp_path / "ollama_pass" / "manual-results").glob("*-ollama.md"))
    assert len(result_files) == 1
    content = result_files[0].read_text(encoding="utf-8")
    assert "PASS" in content
    assert "FAIL" not in content
    assert "Timestamp:" in content
    assert "Model:" in content
    assert "OS:" in content
    assert "Memory:" in content

    # MLX pass
    env_mlx, log_mlx = _make_stub_env(
        tmp_path / "mlx_pass",
        curl_script=_mlx_all_ok_curl(),
        uv_script="echo '2 passed in 0.5s'; exit 0",
    )
    res_mlx = _run_script(RUN_SCRIPT, ["mlx"], env_mlx)
    assert res_mlx.returncode == 0, res_mlx.stdout + res_mlx.stderr

    uv_mlx_args = (log_mlx / "uv.log").read_text(encoding="utf-8")
    assert "pytest manual_tests --no-cov" in uv_mlx_args
    assert "MANUAL_LLM_BACKEND=mlx" in (log_mlx / "uv_env.log").read_text(encoding="utf-8")


def test_run_test_failure_exits_1_and_records_fail_with_output(tmp_path: Path) -> None:
    """When test execution fails, run.sh exits 1 and records FAIL with failure output."""
    env, _ = _make_stub_env(
        tmp_path,
        curl_script=_ollama_all_ok_curl(),
        uv_script="echo 'AssertionError: structured output mismatch' >&2; exit 1",
    )

    res = _run_script(RUN_SCRIPT, ["ollama"], env)

    assert res.returncode == 1
    result_files = list((tmp_path / "manual-results").glob("*-ollama.md"))
    assert len(result_files) == 1
    content = result_files[0].read_text(encoding="utf-8")
    assert "FAIL" in content
    assert "AssertionError: structured output mismatch" in content
    assert "Timestamp:" in content
    assert "Model:" in content
    assert "OS:" in content
    assert "Memory:" in content


def test_run_e2e_invokes_playwright_script(tmp_path: Path) -> None:
    """When e2e preflight passes, run.sh invokes pnpm --filter @starter/web run test:e2e."""
    env, log_dir = _make_stub_env(
        tmp_path,
        curl_script=_e2e_all_ok_curl(),
        pnpm_script="echo '3 passed'; exit 0",
    )

    res = _run_script(RUN_SCRIPT, ["e2e"], env)

    assert res.returncode == 0, res.stdout + res.stderr
    assert "--filter @starter/web run test:e2e" in (log_dir / "pnpm.log").read_text(
        encoding="utf-8"
    )
    result_files = list((tmp_path / "manual-results").glob("*-e2e.md"))
    assert len(result_files) == 1
    assert "PASS" in result_files[0].read_text(encoding="utf-8")


def test_preflight_requires_model_env_vars_without_hardcoded_defaults(tmp_path: Path) -> None:
    """Preflight reports MISSING and exits 3 when model env vars are unset."""
    env_ollama, _ = _make_stub_env(
        tmp_path / "ollama_no_env",
        curl_script=_ollama_all_ok_curl(),
        extra_env={"LLM_PROFILE_FAST": "", "OLLAMA_MODEL": ""},
    )
    res_ollama = _run_script(PREFLIGHT_SCRIPT, ["ollama"], env_ollama)
    assert res_ollama.returncode == 3
    assert any(
        line.startswith("MISSING ollama_model -> ") for line in res_ollama.stdout.splitlines()
    )

    env_mlx, _ = _make_stub_env(
        tmp_path / "mlx_no_env",
        curl_script=_mlx_all_ok_curl(),
        extra_env={"MLX_MODEL_NAME": "", "LLM_PROFILE_FAST": ""},
    )
    res_mlx = _run_script(PREFLIGHT_SCRIPT, ["mlx"], env_mlx)
    assert res_mlx.returncode == 3
    assert any(line.startswith("MISSING mlx_model -> ") for line in res_mlx.stdout.splitlines())


def test_run_records_unset_model_when_env_missing_and_skips_execution(tmp_path: Path) -> None:
    """When model env var is unset, run.sh records NOT_RUN with unset model and no PASS."""
    env, log_dir = _make_stub_env(
        tmp_path,
        curl_script=_ollama_all_ok_curl(),
        extra_env={"LLM_PROFILE_FAST": "", "OLLAMA_MODEL": ""},
    )

    res = _run_script(RUN_SCRIPT, ["ollama"], env)

    assert res.returncode == 3
    assert not (log_dir / "uv.log").exists()
    result_files = list((tmp_path / "manual-results").glob("*-ollama.md"))
    assert len(result_files) == 1
    content = result_files[0].read_text(encoding="utf-8")
    assert "NOT_RUN" in content
    assert "PASS" not in content
    assert "Model: unset" in content


def test_measure_nfr_reports_not_run_and_passes_on_the_runner_exit_code(tmp_path: Path) -> None:
    """The wrapper never reports success without running the measurement."""
    script = REPO_ROOT / "scripts" / "manual" / "measure-nfr.sh"

    env_missing, missing_logs = _make_stub_env(tmp_path / "missing", curl_script="exit 7")
    assert _run_script(script, [], env_missing).returncode == 3
    assert not (missing_logs / "uv.log").exists()

    for code in (0, 1, 3):
        env, logs = _make_stub_env(
            tmp_path / f"rc{code}", curl_script=_e2e_all_ok_curl(), uv_script=f"exit {code}"
        )
        assert _run_script(script, [], env).returncode == code
        assert "measure_nfr.py" in (logs / "uv.log").read_text(encoding="utf-8")


def test_run_nfr_checks_prerequisites_once(tmp_path: Path) -> None:
    """A second check would fail on MLX: the first one uses the model and takes memory."""
    curl_log = tmp_path / "curl.log"
    env, logs = _make_stub_env(
        tmp_path, curl_script=f"printf '%s\\n' \"$*\" >> '{curl_log}'\n{_e2e_all_ok_curl()}"
    )
    res = _run_script(RUN_SCRIPT, ["nfr"], env)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "measure_nfr.py" in (logs / "uv.log").read_text(encoding="utf-8")
    assert curl_log.read_text(encoding="utf-8").count("8000/health") == 1


def _load_live_conftest() -> Any:
    path = REPO_ROOT / "services" / "api" / "manual_tests" / "conftest.py"
    spec = importlib.util.spec_from_file_location("manual_live_conftest", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


OLLAMA_MODELS_URL = "http://127.0.0.1:11434/v1/models"
OLLAMA_LOADED_URL = "http://127.0.0.1:11434/api/ps"
MLX_MODELS_URL = "http://127.0.0.1:8080/v1/models"


def test_live_llm_prerequisites_name_each_missing_item() -> None:
    """Backend, model, and 16 GB exclusivity are each checked for both backends."""
    mod = _load_live_conftest()
    model = {"data": [{"id": "m1"}]}

    def missing(env: dict[str, str], answers: dict[str, Any]) -> list[str]:
        return [line.split()[1] for line in mod.missing_prerequisites(env, answers.get)]

    ollama = {"LLM_PROFILE_FAST": "ollama:m1"}
    assert missing(ollama, {OLLAMA_MODELS_URL: model}) == []
    assert missing({}, {}) == ["ollama_backend", "ollama_model"]
    assert missing({"LLM_PROFILE_FAST": "ollama:m2"}, {OLLAMA_MODELS_URL: model}) == [
        "ollama_model"
    ]
    both = {OLLAMA_MODELS_URL: model, MLX_MODELS_URL: model}
    assert missing(ollama, both) == ["mlx_stopped"]
    assert missing({**ollama, "LOCAL_RAM_PROFILE": "24gb"}, both) == []


def test_live_mlx_prerequisites_rely_on_an_answer_not_the_model_list() -> None:
    """An empty model list is fine when the model answers, and a listed silent model is not."""
    mod = _load_live_conftest()
    env = {"MANUAL_LLM_BACKEND": "mlx", "MLX_MODEL_NAME": "m1"}
    probed: list[str] = []

    def missing(answers: dict[str, Any], *, answering: bool) -> list[str]:
        def probe(model: str) -> bool:
            probed.append(model)
            return answering

        return [line.split()[1] for line in mod.missing_prerequisites(env, answers.get, probe)]

    empty: dict[str, Any] = {"data": []}
    listed = {"data": [{"id": "m1"}]}
    assert missing({MLX_MODELS_URL: empty}, answering=True) == []
    assert missing({MLX_MODELS_URL: listed}, answering=False) == ["mlx_model"]
    loaded = {MLX_MODELS_URL: empty, OLLAMA_LOADED_URL: {"models": [{}]}}
    assert missing(loaded, answering=True) == ["ollama_stopped"]
    assert probed == ["m1"] * 3

    assert missing({}, answering=True) == ["mlx_backend"]
    assert probed == ["m1"] * 3


def test_live_mlx_probe_sends_only_allowlisted_models(monkeypatch: pytest.MonkeyPatch) -> None:
    """The server loads, and may download, any model it is asked for."""
    mod = _load_live_conftest()
    requests: list[Any] = []

    def refuse(request: Any, **_kwargs: Any) -> Any:
        requests.append(request)
        raise mod.urllib.error.URLError("refused")

    monkeypatch.setattr(mod.urllib.request, "urlopen", refuse)
    assert mod.mlx_model_answers("example/not-allowed") is False
    assert requests == []
    assert mod.mlx_model_answers("ibm-granite/granite-4.2-8b-q4-mlx") is False
    assert [r.full_url for r in requests] == ["http://127.0.0.1:8080/v1/chat/completions"]


def test_live_llm_session_exits_with_not_run_code(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing prerequisites end the session with exit code 3, not a test failure."""
    mod = _load_live_conftest()
    monkeypatch.setattr(mod, "missing_prerequisites", lambda _env: ["MISSING x -> y"])
    with pytest.raises(pytest.exit.Exception) as exc_info:
        mod.pytest_sessionstart(None)
    assert exc_info.value.returncode == 3


def test_manual_tests_stay_out_of_the_default_test_paths() -> None:
    """`mise run test:py` must never start a live model."""
    pyproject = tomllib.loads(
        (REPO_ROOT / "services" / "api" / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert pyproject["tool"]["pytest"]["ini_options"]["testpaths"] == ["tests"]
