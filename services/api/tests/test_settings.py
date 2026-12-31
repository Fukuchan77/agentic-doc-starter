"""Unit tests for Agent API runtime settings validation and test harness invariants."""

from __future__ import annotations

import os
import tomllib
import warnings
from pathlib import Path

import pydantic_ai.models
import pytest
from pydantic import ValidationError

from app.config.settings import ALLOWED_CHAT_MODELS, Settings, get_settings
from app.llm.factory import build_pydantic_model, resolve_model_spec

API_ROOT = Path(__file__).resolve().parents[1]
SETTINGS_ENV_KEYS = (
    "APP_ENV",
    "ACCESS_GUARD",
    "LOCAL_RAM_PROFILE",
    "OLLAMA_BASE_URL",
    "MLX_BASE_URL",
    "OLLAMA_CONTEXT_LENGTH",
    "CHAT_REQUEST_TIMEOUT",
    "LLM_PROFILE_FAST",
    "LLM_PROFILE_REASONING",
    "REVIEW_AMOUNT_THRESHOLD",
)


@pytest.fixture(autouse=True)
def _clean_settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in SETTINGS_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    get_settings.cache_clear()


def test_default_local_profiles_resolve(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROFILE_FAST", "ollama:granite4.2:8b")
    monkeypatch.setenv("LLM_PROFILE_REASONING", "ollama:granite4.2:8b")

    settings = Settings()
    assert resolve_model_spec(settings, "fast") == "ollama:granite4.2:8b"
    assert resolve_model_spec(settings, "reasoning") == "ollama:granite4.2:8b"


@pytest.mark.parametrize(
    "bad_model",
    [
        "ollama:not-allowed:1b",
        "",
        "   ",
        "granite4.2:8b",
        "ollama:qwen3:8b",
    ],
)
def test_disallowed_model_rejected_with_allowlist_hint(
    monkeypatch: pytest.MonkeyPatch, bad_model: str
) -> None:
    monkeypatch.setenv("LLM_PROFILE_FAST", bad_model)

    with pytest.raises(ValidationError) as exc_info:
        Settings()

    assert "ALLOWED_CHAT_MODELS" in str(exc_info.value)


def test_disallowed_reasoning_model_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROFILE_REASONING", "ollama:not-allowed:1b")

    with pytest.raises(ValidationError) as exc_info:
        Settings()

    assert "ALLOWED_CHAT_MODELS" in str(exc_info.value)


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://192.168.0.5:11434/v1",
        "http://localhost:11434/v1",
        "http://[::1]:11434/v1",
        "ftp://127.0.0.1:11434/v1",
        "",
        "   ",
        "not-a-url",
    ],
)
def test_ollama_base_url_rejects_non_loopback_ipv4(
    monkeypatch: pytest.MonkeyPatch, bad_url: str
) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", bad_url)

    with pytest.raises(ValidationError):
        Settings()


def test_ollama_base_url_accepts_loopback_ipv4(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1")

    settings = Settings()
    assert settings.ollama_base_url == "http://127.0.0.1:11434/v1"


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://192.168.0.5:8080/v1",
        "http://localhost:8080/v1",
        "http://[::1]:8080/v1",
        "ftp://127.0.0.1:8080/v1",
        "",
        "   ",
    ],
)
def test_mlx_base_url_rejects_non_loopback_ipv4(
    monkeypatch: pytest.MonkeyPatch, bad_url: str
) -> None:
    monkeypatch.setenv("LLM_PROFILE_FAST", "mlx:ibm-granite/granite-4.2-8b-q4-mlx")
    monkeypatch.setenv("LLM_PROFILE_REASONING", "mlx:ibm-granite/granite-4.2-8b-q4-mlx")
    monkeypatch.setenv("MLX_BASE_URL", bad_url)

    with pytest.raises(ValidationError):
        Settings()


def test_mlx_base_url_accepts_loopback_ipv4(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROFILE_FAST", "mlx:ibm-granite/granite-4.2-8b-q4-mlx")
    monkeypatch.setenv("LLM_PROFILE_REASONING", "mlx:ibm-granite/granite-4.2-8b-q4-mlx")
    monkeypatch.setenv("MLX_BASE_URL", "http://127.0.0.1:8080/v1")

    settings = Settings()
    assert settings.mlx_base_url == "http://127.0.0.1:8080/v1"


def test_16gb_profile_context_length_bounds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOCAL_RAM_PROFILE", "16gb")
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "8192")
    assert Settings().ollama_context_length == 8192

    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "8193")
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize("bad_ctx", ["0", "-1", "abc"])
def test_context_length_rejects_non_positive_and_invalid_values(
    monkeypatch: pytest.MonkeyPatch, bad_ctx: str
) -> None:
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", bad_ctx)

    with pytest.raises(ValidationError):
        Settings()


def test_16gb_profile_rejects_two_distinct_local_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOCAL_RAM_PROFILE", "16gb")
    monkeypatch.setenv("LLM_PROFILE_FAST", "ollama:granite4.2:8b")
    monkeypatch.setenv("LLM_PROFILE_REASONING", "ollama:granite4.2:3b")

    with pytest.raises(ValidationError):
        Settings()


def test_16gb_profile_rejects_mixed_ollama_and_mlx_local_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOCAL_RAM_PROFILE", "16gb")
    monkeypatch.setenv("LLM_PROFILE_FAST", "ollama:granite4.2:8b")
    monkeypatch.setenv("LLM_PROFILE_REASONING", "mlx:ibm-granite/granite-4.2-8b-q4-mlx")

    with pytest.raises(ValidationError):
        Settings()


def test_16gb_profile_accepts_one_local_and_one_cloud_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOCAL_RAM_PROFILE", "16gb")
    monkeypatch.setenv("LLM_PROFILE_FAST", "ollama:granite4.2:8b")
    monkeypatch.setenv("LLM_PROFILE_REASONING", "azure:gpt-5-mini")

    settings = Settings()
    assert settings.llm_profile_fast == "ollama:granite4.2:8b"
    assert settings.llm_profile_reasoning == "azure:gpt-5-mini"


def test_24gb_profile_context_length_bounds_and_multiple_local_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOCAL_RAM_PROFILE", "24gb")
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "16384")
    monkeypatch.setenv("LLM_PROFILE_FAST", "ollama:granite4.2:8b")
    monkeypatch.setenv("LLM_PROFILE_REASONING", "ollama:granite4.2:3b")

    settings = Settings()
    assert settings.ollama_context_length == 16384

    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "16385")
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize("bad_ram", ["8gb", "32gb", "", "  "])
def test_invalid_ram_profile_rejected(monkeypatch: pytest.MonkeyPatch, bad_ram: str) -> None:
    monkeypatch.setenv("LOCAL_RAM_PROFILE", bad_ram)

    with pytest.raises(ValidationError):
        Settings()


def test_hitl_confidence_threshold_removed() -> None:
    assert "hitl_confidence_threshold" not in Settings.model_fields
    assert not hasattr(Settings(), "hitl_confidence_threshold")


@pytest.mark.parametrize("valid_timeout", ["10", "180", "240"])
def test_chat_request_timeout_accepts_valid_range(
    monkeypatch: pytest.MonkeyPatch, valid_timeout: str
) -> None:
    monkeypatch.setenv("CHAT_REQUEST_TIMEOUT", valid_timeout)
    assert Settings().chat_request_timeout == int(valid_timeout)


@pytest.mark.parametrize("invalid_timeout", ["0", "9", "241", "600", "abc"])
def test_chat_request_timeout_rejects_out_of_range(
    monkeypatch: pytest.MonkeyPatch, invalid_timeout: str
) -> None:
    monkeypatch.setenv("CHAT_REQUEST_TIMEOUT", invalid_timeout)
    with pytest.raises(ValidationError):
        Settings()


def test_access_guard_accepts_unset_or_dev_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings().access_guard is None

    monkeypatch.setenv("ACCESS_GUARD", "dev_headers")
    assert Settings().access_guard == "dev_headers"


@pytest.mark.parametrize("bad_guard", ["", "   ", "none", "jwt", "oidc"])
def test_access_guard_rejects_unknown_values(
    monkeypatch: pytest.MonkeyPatch, bad_guard: str
) -> None:
    monkeypatch.setenv("ACCESS_GUARD", bad_guard)
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize(
    ("fast_profile", "reasoning_profile"),
    [
        ("azure:gpt-5-mini", "azure:gpt-5"),
        ("anthropic:claude-haiku", "anthropic:claude-sonnet"),
        ("google:gemini-flash", "google:gemini-pro"),
    ],
)
def test_cloud_profiles_accepted_via_env_without_local_url_validation(
    monkeypatch: pytest.MonkeyPatch,
    fast_profile: str,
    reasoning_profile: str,
) -> None:
    monkeypatch.setenv("LLM_PROFILE_FAST", fast_profile)
    monkeypatch.setenv("LLM_PROFILE_REASONING", reasoning_profile)
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://192.168.0.5:11434/v1")
    monkeypatch.setenv("MLX_BASE_URL", "http://192.168.0.5:8080/v1")

    settings = Settings()
    assert settings.llm_profile_fast == fast_profile
    assert settings.llm_profile_reasoning == reasoning_profile


def test_get_settings_returns_cached_instance() -> None:
    first = get_settings()
    second = get_settings()
    assert first is second


def test_test_harness_offline_and_blocks_real_model_requests() -> None:
    assert os.environ.get("HF_HUB_OFFLINE") == "1"
    assert pydantic_ai.models.ALLOW_MODEL_REQUESTS is False
    with pytest.raises(DeprecationWarning):
        warnings.warn("deprecated API used", DeprecationWarning, stacklevel=1)


def test_pyproject_pytest_and_coverage_configuration() -> None:
    data = tomllib.loads((API_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pytest_cfg = data["tool"]["pytest"]["ini_options"]
    assert pytest_cfg["testpaths"] == ["tests"]
    assert "HF_HUB_OFFLINE=1" in pytest_cfg["env"]
    assert "error::DeprecationWarning" in pytest_cfg["filterwarnings"]

    addopts: list[str] = pytest_cfg["addopts"]
    assert "--cov=app" in addopts
    assert "--cov-branch" in addopts
    assert "--cov-fail-under=80" in addopts


def test_model_id_literals_appear_only_in_allowlist_definition() -> None:
    settings_path = API_ROOT / "app/config/settings.py"
    source = settings_path.read_text(encoding="utf-8")
    for model_id in ALLOWED_CHAT_MODELS:
        assert source.count(f'"{model_id}"') == 1


def test_factory_rechecks_allowlist_when_settings_skip_validation() -> None:
    settings = Settings().model_copy(update={"llm_profile_fast": "ollama:not-allowed:1b"})

    with pytest.raises(ValueError, match="not permitted by ALLOWED_CHAT_MODELS"):
        build_pydantic_model(settings, "fast")
