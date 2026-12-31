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
        (
            "apps/x/embed1.ts",
            'const model = "embeddinggemma";\n',
            'const model = "embeddinggemma";',
        ),
        (
            "services/x/embed2.py",
            'MODEL = "granite-embedding:278m"\n',
            'MODEL = "granite-embedding:278m"',
        ),
        (
            "services/x/embed3.py",
            'MODEL = "ibm-granite/granite-embedding-311m-multilingual-r2"\n',
            'MODEL = "ibm-granite/granite-embedding-311m-multilingual-r2"',
        ),
        (
            "services/x/embed4.py",
            'MODEL = "cl-nagoya/ruri-v3-310m"\n',
            'MODEL = "cl-nagoya/ruri-v3-310m"',
        ),
        (
            "services/x/embed5.py",
            'MODEL = "azure:text-embedding-3-large"\n',
            'MODEL = "azure:text-embedding-3-large"',
        ),
        (
            "services/x/embed6.py",
            'MODEL = "cohere:embed-v4"\n',
            'MODEL = "cohere:embed-v4"',
        ),
        (
            "scripts/manual/preflight.sh",
            'ollama_profile="${LLM_PROFILE_FAST:-ollama:granite4.2:8b}"\n',
            'ollama_profile="${LLM_PROFILE_FAST:-ollama:granite4.2:8b}"',
        ),
        (
            "scripts/manual/run.sh",
            'model_info="${MLX_MODEL_NAME:-ibm-granite/granite-4.2-8b-q4-mlx}"\n',
            'model_info="${MLX_MODEL_NAME:-ibm-granite/granite-4.2-8b-q4-mlx}"',
        ),
        (
            "scripts/mlx-serve.sh",
            'model="${MLX_MODEL_NAME:-ibm-granite/granite-4.2-8b-q4-mlx}"\n',
            'model="${MLX_MODEL_NAME:-ibm-granite/granite-4.2-8b-q4-mlx}"',
        ),
        (
            "apps/x/models.ts",
            'const models = ["embeddinggemma"];\n',
            'const models = ["embeddinggemma"];',
        ),
        (
            "apps/x/models_multiline.ts",
            'const models = [\n  "granite-embedding:278m",\n];\n',
            '"granite-embedding:278m"',
        ),
        (
            "apps/x/models_map.mts",
            "export const m = { embed: ['cl-nagoya/ruri-v3-310m'] };\n",
            "'cl-nagoya/ruri-v3-310m'",
        ),
        (
            "apps/x/models_tpl.ts",
            "const m = [`azure:text-embedding-3-large`];\n",
            "`azure:text-embedding-3-large`",
        ),
        (
            "services/x/models_list.py",
            'MODELS = ["granite-embedding:278m"]\n',
            'MODELS = ["granite-embedding:278m"]',
        ),
        (
            "services/x/models_set.py",
            "MODELS = {'cohere:embed-v4', 'gpt-5-mini'}\n",
            "'cohere:embed-v4'",
        ),
        (
            "services/x/models_dict.py",
            'CFG = {"chat": ["claude-sonnet"]}\n',
            '"claude-sonnet"',
        ),
        (
            "services/x/models.json",
            '{"models": ["embeddinggemma", "gpt-5"]}\n',
            '"embeddinggemma"',
        ),
        (
            "services/x/models_flow.yaml",
            "models: [embeddinggemma]\n",
            "models: [embeddinggemma]",
        ),
        (
            "services/x/models_block.yaml",
            "models:\n  - embeddinggemma\n",
            "- embeddinggemma",
        ),
        (
            "services/x/models_block_quoted.yml",
            'models:\n  - "granite-embedding:278m"\n',
            '"granite-embedding:278m"',
        ),
        (
            "services/x/models.toml",
            'models = ["embeddinggemma", "gpt-5"]\n',
            'models = ["embeddinggemma", "gpt-5"]',
        ),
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


def _prohibited_tokens() -> tuple[str, ...]:
    """Read the prohibited-origin tokens enforced by the origin policy gate."""
    source = (REPO_ROOT / "scripts" / "check-origin-policy.py").read_text(encoding="utf-8")
    block = re.search(r"^PROHIBITED_MODEL_TOKENS[^=]*=\s*\((.*?)^\)", source, re.M | re.S)
    assert block is not None
    tokens = tuple(re.findall(r'"([^"]+)"', block.group(1)))
    assert tokens
    return tokens


@pytest.mark.parametrize("token", _prohibited_tokens())
def test_detects_every_prohibited_origin_token(tmp_path: Path, token: str) -> None:
    """Every token the origin gate prohibits is also rejected as a hardcoded ID."""
    _write_file(tmp_path, "apps/x/a.ts", f'const m = ["{token}x"];\n')

    result = _run_gate(root=tmp_path)

    assert result.returncode == 1
    assert "apps/x/a.ts" in result.stdout


@pytest.mark.parametrize(
    ("rel_path", "content"),
    [
        ("apps/x/a.ts", 'const models = ["BAAI/bge-m3"];\n'),
        ("apps/x/a.ts", 'const m = "qwen/Qwen2.5-7B-Instruct";\n'),
        ("services/x/a.py", 'M = "mlx-community/Qwen2.5-7B"\n'),
        ("services/x/a.py", 'CFG = {"chat": "ollama:DeepSeek-r1"}\n'),
        ("services/x/a.yaml", "models:\n  - BAAI/bge-m3\n"),
        ("services/x/a.json", '{"model": "THUDM/glm-4"}\n'),
        ("services/x/a.toml", 'models = ["01-ai/Yi-34B"]\n'),
        ("scripts/a.sh", 'm="${M:-moonshot/kimi-k2}"\n'),
    ],
)
def test_detects_prohibited_model_ids_in_any_syntax(
    tmp_path: Path,
    rel_path: str,
    content: str,
) -> None:
    """Prohibited IDs fail regardless of case, vendor prefix, or container syntax."""
    _write_file(tmp_path, rel_path, content)

    result = _run_gate(root=tmp_path)

    assert result.returncode == 1
    assert rel_path in result.stdout


@pytest.mark.parametrize(
    ("rel_path", "content"),
    [
        ("apps/x/a.ts", '// Historical note: "granite4.2:8b" was evaluated here.\n'),
        ("apps/x/a.ts", '  /* "qwen2.5" is prohibited */\n'),
        ("apps/x/a.ts", '/**\n * Never use "BAAI/bge-m3".\n */\n'),
        ("services/x/a.py", '    # "gpt-5-mini" was the old default\n'),
        ("scripts/a.sh", '# e.g. "deepseek-r1" is rejected\n'),
        ("services/x/a.yaml", "# model: gemini-pro\n"),
        ("services/x/a.toml", '# model = "gpt-5"\n'),
        ("apps/x/a.ts", 'const name = "dayi-report";\n'),
    ],
)
def test_comment_lines_and_embedded_substrings_pass(
    tmp_path: Path,
    rel_path: str,
    content: str,
) -> None:
    """Comment-only lines and tokens inside an unrelated word are not violations."""
    _write_file(tmp_path, rel_path, content)

    result = _run_gate(root=tmp_path)

    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize(
    ("rel_path", "content"),
    [
        ("apps/x/a.ts", '/* default */ const m = "gpt-5";\n'),
        ("apps/x/a.ts", '/*\n * note\n */ const m = "gpt-5";\n'),
        ("apps/x/a.ts", 'class A {\n  #model = "gpt-5";\n}\n'),
        ("apps/x/a.ts", 'const m = "gpt-5"; // default\n'),
        ("services/x/a.py", 'M = "gpt-5"  # default\n'),
    ],
)
def test_code_beside_a_comment_is_still_detected(
    tmp_path: Path,
    rel_path: str,
    content: str,
) -> None:
    """Skipping comment lines must not hide code that shares a line with a comment."""
    _write_file(tmp_path, rel_path, content)

    result = _run_gate(root=tmp_path)

    assert result.returncode == 1


@pytest.mark.parametrize("suffix", ["js", "jsx", "mjs", "cjs", "cts"])
def test_detects_model_ids_in_every_javascript_suffix(tmp_path: Path, suffix: str) -> None:
    """Every JavaScript and TypeScript source suffix is scanned."""
    rel_path = f"apps/x/a.{suffix}"
    _write_file(tmp_path, rel_path, 'const model = "gpt-5";\n')

    result = _run_gate(root=tmp_path)

    assert result.returncode == 1
    assert rel_path in result.stdout


@pytest.mark.parametrize("suffix", ["js", "jsx", "mjs", "cjs", "cts"])
def test_javascript_comments_and_spec_files_pass(tmp_path: Path, suffix: str) -> None:
    """Comment-only lines and spec files are ignored for every suffix."""
    _write_file(tmp_path, f"apps/x/a.{suffix}", '// "gpt-5"\n/*\n * "gpt-5"\n */\n')
    _write_file(tmp_path, f"apps/x/a.spec.{suffix}", 'const model = "gpt-5";\n')

    result = _run_gate(root=tmp_path)

    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize(
    "content",
    [
        'const s = {\n  * model() { const model = "gpt-5"; yield model; },\n};\n',
        'const n = 2\n  * pick("gpt-5");\n',
        '/* closed */\nclass A {\n  * m() { yield "gpt-5"; }\n}\n',
        '/*\n * note\n */\nclass A {\n  * m() { yield "gpt-5"; }\n}\n',
        'const glob = "src/**/*.ts";\nclass A {\n  * m() { yield "gpt-5"; }\n}\n',
    ],
)
def test_leading_asterisk_outside_a_block_comment_is_code(tmp_path: Path, content: str) -> None:
    """A line starting with an asterisk is a comment only inside a block comment."""
    _write_file(tmp_path, "apps/x/a.ts", content)

    result = _run_gate(root=tmp_path)

    assert result.returncode == 1
