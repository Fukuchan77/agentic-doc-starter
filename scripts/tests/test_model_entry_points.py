"""Tests that only the approved modules may import a model SDK."""
# ruff: noqa: S101, S603

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = REPO_ROOT / "services" / "api"


def _ruff_codes(filename: str, source: str) -> set[str]:
    """Lint source as if it were stored at filename in services/api."""
    result = subprocess.run(
        [
            str(Path(sys.executable).with_name("ruff")),
            "check",
            "--no-cache",
            "--output-format=json",
            f"--stdin-filename={filename}",
            "-",
        ],
        input=source,
        capture_output=True,
        text=True,
        cwd=API_ROOT,
        check=False,
    )
    assert result.returncode in {0, 1}, result.stderr
    return {finding["code"] for finding in json.loads(result.stdout)}


@pytest.mark.parametrize(
    "source",
    [
        "from pydantic_ai import Agent\n",
        "import pydantic_ai\n\nAGENT = pydantic_ai.Agent()\n",
        "from pydantic_ai.models.openai import OpenAIChatModel\n",
        "from pydantic_ai.providers.openai import OpenAIProvider\n",
        "from pydantic_ai.direct import model_request\n",
        "import openai\n",
        "from anthropic import Anthropic\n",
        "from google import genai\n",
    ],
)
def test_python_model_construction_is_limited_to_the_factory(source: str) -> None:
    """Ruff rejects a model SDK import in app code and allows it in factory.py."""
    assert "TID251" in _ruff_codes("app/agents/review.py", source)
    assert "TID251" not in _ruff_codes("app/llm/factory.py", source)


def test_python_code_may_import_other_pydantic_ai_names() -> None:
    """Names that cannot construct a model stay available."""
    assert "TID251" not in _ruff_codes(
        "app/agents/review.py", "from pydantic_ai import RunContext\n"
    )


@pytest.mark.parametrize("module", ["@ai-sdk/openai", "@anthropic-ai/sdk", "openai"])
def test_typescript_model_sdk_is_limited_to_the_registry(tmp_path: Path, module: str) -> None:
    """Biome rejects a provider SDK import everywhere except registry.ts."""
    elsewhere = "apps/web/src/app/api/chat/route.ts"
    registry = "apps/web/src/lib/ai/registry.ts"
    shutil.copy(REPO_ROOT / "biome.json", tmp_path)
    (tmp_path / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
    for rel_path in (elsewhere, registry):
        target = tmp_path / rel_path
        target.parent.mkdir(parents=True)
        target.write_text(f'export {{ x }} from "{module}";\n', encoding="utf-8")

    result = subprocess.run(
        [str(REPO_ROOT / "node_modules/.bin/biome"), "lint"],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "noRestrictedImports" in output
    assert f"{elsewhere}:1:" in output
    assert f"{registry}:1:" not in output
