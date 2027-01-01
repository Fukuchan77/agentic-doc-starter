"""Fixtures and prerequisite checks for manual live-LLM smoke tests (Ollama/MLX)."""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import TYPE_CHECKING, Any

import pytest

from app.config.settings import ALLOWED_CHAT_MODELS

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

OLLAMA_BASE_URL = "http://127.0.0.1:11434"
MLX_BASE_URL = "http://127.0.0.1:8080"
MLX_PROBE_TIMEOUT_SECONDS = 120
NOT_RUN_EXIT_CODE = 3


def _fetch_json(url: str) -> Any | None:
    """Return the JSON body of a loopback URL, or None when it does not answer."""
    if not url.startswith("http://127.0.0.1:"):
        return None
    try:
        with urllib.request.urlopen(url, timeout=3) as resp:  # noqa: S310 - loopback only
            return json.loads(resp.read())
    except urllib.error.URLError, TimeoutError, OSError, ValueError:
        return None


def mlx_model_answers(model: str) -> bool:
    """Return whether the MLX server completes one token with the model.

    `/v1/models` cannot tell: mlx-lm lists only models that have a weight index file, so a
    working model whose weights are a single file is never listed. The server loads, and may
    download, any model a request names, so only allowlisted models are sent.
    """
    if f"mlx:{model}" not in ALLOWED_CHAT_MODELS:
        return False
    body = {"model": model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 1}
    request = urllib.request.Request(  # noqa: S310 - loopback only
        f"{MLX_BASE_URL}/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(  # noqa: S310 - loopback only
            request, timeout=MLX_PROBE_TIMEOUT_SECONDS
        ) as resp:
            return bool(json.loads(resp.read()).get("choices"))
    except urllib.error.URLError, TimeoutError, OSError, ValueError:
        return False


def active_backend(env: Mapping[str, str]) -> str:
    """Return the backend selected for this run."""
    return env.get("MANUAL_LLM_BACKEND", "ollama").strip().lower()


def active_model_spec(env: Mapping[str, str]) -> str:
    """Return the provider:model spec for the active backend, or an empty string."""
    backend = active_backend(env)
    profile = env.get("LLM_PROFILE_FAST", "")
    if profile.startswith(f"{backend}:"):
        return profile
    name = env.get("MLX_MODEL_NAME" if backend == "mlx" else "OLLAMA_MODEL", "")
    return f"{backend}:{name}" if name else ""


def missing_prerequisites(
    env: Mapping[str, str],
    fetch: Callable[[str], Any | None] = _fetch_json,
    mlx_answers: Callable[[str], bool] = mlx_model_answers,
) -> list[str]:
    """Return one `MISSING <item> -> <command>` line per unmet prerequisite."""
    backend = active_backend(env)
    is_mlx = backend == "mlx"
    base_url = MLX_BASE_URL if is_mlx else OLLAMA_BASE_URL
    lines: list[str] = []

    listing = fetch(f"{base_url}/v1/models")
    if listing is None:
        start = "mise run mlx:serve" if is_mlx else "ollama serve"
        lines.append(f"MISSING {backend}_backend -> {start}")

    model = active_model_spec(env).partition(":")[2]
    if not model:
        variable = "MLX_MODEL_NAME" if is_mlx else "LLM_PROFILE_FAST"
        lines.append(f"MISSING {backend}_model -> Set {variable} (see .env.example)")
    elif is_mlx:
        if listing is not None and not mlx_answers(model):
            lines.append("MISSING mlx_model -> mise run mlx:serve")
    elif listing is not None and model not in {m["id"] for m in listing.get("data") or []}:
        lines.append(f"MISSING ollama_model -> ollama pull {model}")

    # 16 GB machines cannot hold both runtimes' models at once.
    if env.get("LOCAL_RAM_PROFILE", "16gb") == "16gb":
        if is_mlx:
            loaded = fetch(f"{OLLAMA_BASE_URL}/api/ps")
            if loaded is not None and loaded.get("models"):
                lines.append("MISSING ollama_stopped -> ollama ps && ollama stop <model>")
        elif fetch(f"{MLX_BASE_URL}/v1/models") is not None:
            lines.append("MISSING mlx_stopped -> Stop the MLX server")
    return lines


def pytest_sessionstart(session: pytest.Session) -> None:
    """Exit with the NOT_RUN code when the live backend is not ready."""
    _ = session
    lines = missing_prerequisites(os.environ)
    if lines:
        sys.stderr.write("\n".join(lines) + "\n")
        pytest.exit("Manual LLM prerequisites are missing", returncode=NOT_RUN_EXIT_CODE)


@pytest.fixture(scope="session")
def manual_model_spec() -> str:
    """Return the provider:model spec of the live backend."""
    return active_model_spec(os.environ)


@pytest.fixture(scope="session")
def manual_tenant_id() -> str:
    """Return a tenant that no other run shares."""
    return f"tenant-manual-{int(time.time())}"
