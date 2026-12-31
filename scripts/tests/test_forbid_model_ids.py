"""Tests for scripts/forbid-model-ids.sh hardcoded model ID policy gate."""

# ruff: noqa: S101  # pytest assertions are standard in test modules

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "forbid-model-ids.sh"
BASH_BIN = "/usr/bin/env"


def _run_gate(
    root: Path | None = None,
    extra_args: list[str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run forbid-model-ids.sh against the given root directory."""
    cmd = [BASH_BIN, "bash", str(SCRIPT_PATH)]
    if root is not None:
        cmd.extend(["--root", str(root)])
    if extra_args:
        cmd.extend(extra_args)
    return subprocess.run(  # noqa: S603  # invokes repository script with controlled test paths
        cmd,
        capture_output=True,
        text=True,
        check=False,
    )


def _write_file(root: Path, rel_path: str, content: str) -> Path:
    """Create a file relative to root with the given content."""
    target = root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


@pytest.mark.parametrize(
    ("rel_path", "content", "expected_snippet"),
    [
        ("apps/x/a.ts", 'const m = "granite4.2:8b";\n', 'const m = "granite4.2:8b";'),
        ("apps/x/a.ts", "const m = 'granite4.2:8b';\n", "const m = 'granite4.2:8b';"),
        ("apps/x/a.ts", "const m = `granite4.2:8b`;\n", "const m = `granite4.2:8b`;"),
        (
            "apps/x/b.mts",
            'export const m = "granite4.2:8b";\n',
            'export const m = "granite4.2:8b";',
        ),
        (
            "apps/x/b.mts",
            "export const m = 'granite4.2:8b';\n",
            "export const m = 'granite4.2:8b';",
        ),
        (
            "apps/x/b.mts",
            "export const m = `granite4.2:8b`;\n",
            "export const m = `granite4.2:8b`;",
        ),
        ("services/x/c.py", 'MODEL = "gpt-5-mini"\n', 'MODEL = "gpt-5-mini"'),
        ("services/x/d.json", '{"model": "claude-sonnet"}\n', '{"model": "claude-sonnet"}'),
        ("services/x/e.yaml", "model: gemini-pro\n", "model: gemini-pro"),
        ("services/x/e.yml", "model: gemini-pro\n", "model: gemini-pro"),
        ("services/x/f.toml", 'model = "gpt-5"\n', 'model = "gpt-5"'),
        ("apps/my app/my file.ts", 'const m = "granite4.2:8b";\n', 'const m = "granite4.2:8b";'),
    ],
)
def test_detects_hardcoded_model_id_violations(
    tmp_path: Path,
    rel_path: str,
    content: str,
    expected_snippet: str,
) -> None:
    """Hardcoded model IDs in scanned source and config files must fail with file and line."""
    _write_file(tmp_path, rel_path, content)

    result = _run_gate(root=tmp_path)

    assert result.returncode == 1
    combined_output = f"{result.stdout}\n{result.stderr}"
    assert rel_path in combined_output
    assert expected_snippet in combined_output


def test_clean_temp_directory_passes(tmp_path: Path) -> None:
    """A workspace without hardcoded model IDs exits 0 and prints OK."""
    _write_file(tmp_path, "apps/web/src/index.ts", 'export const profile = "fast";\n')
    _write_file(tmp_path, "packages/shared/src/config.mts", "export const role = 'approver';\n")
    _write_file(tmp_path, "services/api/app/main.py", 'PROFILE = "reasoning"\n')
    _write_file(tmp_path, "services/api/config.json", '{"profile": "fast"}\n')
    _write_file(tmp_path, "services/api/config.yaml", "profile: fast\n")
    _write_file(tmp_path, "services/api/config.toml", 'profile = "fast"\n')

    result = _run_gate(root=tmp_path)

    assert result.returncode == 0
    assert "OK" in result.stdout


def test_empty_temp_directory_passes(tmp_path: Path) -> None:
    """An empty root without apps, packages, or services directories exits 0 with OK."""
    result = _run_gate(root=tmp_path)

    assert result.returncode == 0
    assert "OK" in result.stdout


@pytest.mark.parametrize(
    ("rel_path", "content"),
    [
        (
            "packages/config/src/model-allowlist.ts",
            'export const DEFAULT = "granite4.2:8b";\n',
        ),
        (
            "services/api/app/config/settings.py",
            'DEFAULT_MODEL = "gpt-5-mini"\n',
        ),
        (
            "services/doc/app/config.py",
            'DEFAULT_MODEL = "granite4.2:8b"\n',
        ),
        (
            "apps/web/tests/fixture.ts",
            'const model = "claude-sonnet";\n',
        ),
        (
            "services/api/tests/test_sample.py",
            'MODEL = "gpt-5-mini"\n',
        ),
        (
            "apps/web/src/sample.spec.ts",
            "const model = 'granite4.2:8b';\n",
        ),
        (
            "packages/schemas/src/generated/api-service.ts",
            'export const example = "gpt-5";\n',
        ),
        (
            "apps/web/pnpm-lock.yaml",
            "model: gemini-pro\n",
        ),
        (
            "services/api/uv.lock",
            'name = "gpt-5-mini"\n',
        ),
        (
            "apps/web/node_modules/some-pkg/index.ts",
            'const model = "granite4.2:8b";\n',
        ),
    ],
)
def test_excluded_paths_are_allowed(
    tmp_path: Path,
    rel_path: str,
    content: str,
) -> None:
    """Allowlist SSOTs, tests, generated contracts, lockfiles, and vendor dirs exit 0."""
    _write_file(tmp_path, rel_path, content)

    result = _run_gate(root=tmp_path)

    assert result.returncode == 0
    assert "OK" in result.stdout


def test_every_exclusion_has_a_reason_comment() -> None:
    """Every exclusion entry in forbid-model-ids.sh must have a matching reason comment."""
    script_text = SCRIPT_PATH.read_text(encoding="utf-8")
    lines = script_text.splitlines()

    array_names = ("EXCLUDE_DIRS", "EXCLUDE_PATH_PATTERNS")
    total_exclusions = 0
    total_reason_comments = 0

    for array_name in array_names:
        start_pattern = re.compile(rf"^{array_name}=\(\s*$")
        start_idx = next(
            (idx for idx, line in enumerate(lines) if start_pattern.match(line)),
            None,
        )
        assert start_idx is not None, f"Expected {array_name} array in {SCRIPT_PATH.name}"

        end_idx = next(
            (idx for idx in range(start_idx + 1, len(lines)) if lines[idx].strip() == ")"),
            None,
        )
        assert end_idx is not None, f"Unterminated {array_name} array in {SCRIPT_PATH.name}"

        body_lines = [line.strip() for line in lines[start_idx + 1 : end_idx] if line.strip()]
        pending_reason = False
        for line in body_lines:
            if line.startswith("# Reason:"):
                reason_text = line.removeprefix("# Reason:").strip()
                assert reason_text, "Exclusion reason comment must not be empty"
                assert not pending_reason, "Consecutive reason comments without an exclusion entry"
                pending_reason = True
                total_reason_comments += 1
            elif line.startswith("#"):
                continue
            else:
                assert pending_reason, f"Exclusion entry {line!r} is missing a '# Reason:' comment"
                pending_reason = False
                total_exclusions += 1

        assert not pending_reason, f"Dangling '# Reason:' comment in {array_name}"

    assert total_exclusions > 0
    assert total_reason_comments == total_exclusions


def test_real_repository_passes() -> None:
    """Running forbid-model-ids.sh against the real repository exits 0."""
    result = _run_gate()

    assert result.returncode == 0
    assert "OK" in result.stdout


@pytest.mark.parametrize(
    "extra_args",
    [
        ["--root"],
        ["--unknown-flag"],
        ["--root", "/nonexistent-forbid-model-ids-dir-999999"],
    ],
)
def test_invalid_cli_arguments_fail(extra_args: list[str]) -> None:
    """Invalid or incomplete CLI flags must exit non-zero with a message on stderr."""
    result = _run_gate(extra_args=extra_args)

    assert result.returncode != 0
    assert result.stderr.strip() != ""
