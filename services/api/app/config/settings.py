"""Application settings and US/EU/JP model allowlist for services/api."""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from typing import Literal, Self
from urllib.parse import urlparse

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_LOCAL_CHAT_MODEL: str = "ollama:granite4.2:8b"

ALLOWED_CHAT_MODELS: frozenset[str] = frozenset(
    {
        DEFAULT_LOCAL_CHAT_MODEL,
        "ollama:granite4.2:3b",
        "ollama:gemma4:e2b-mlx",
        "ollama:gemma4:e4b-mlx",
        "mlx:ibm-granite/granite-4.2-8b-q4-mlx",
        "azure:gpt-5-mini",
        "azure:gpt-5",
        "anthropic:claude-haiku",
        "anthropic:claude-sonnet",
        "google:gemini-flash",
        "google:gemini-pro",
    }
)

LOCAL_PROVIDERS: frozenset[str] = frozenset({"ollama", "mlx"})
RAM_PROFILE_MAX_CONTEXT: dict[Literal["16gb", "24gb"], int] = {
    "16gb": 8192,
    "24gb": 16384,
}


def _provider_of(model_spec: str) -> str:
    return model_spec.partition(":")[0]


def _validate_loopback_url(url: str, field_name: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or parsed.hostname != "127.0.0.1":
        msg = f"{field_name} must use http or https with host 127.0.0.1, got '{url}'."
        raise ValueError(msg)


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["local", "staging", "production"] = "local"
    access_guard: Literal["dev_headers"] | None = None
    local_ram_profile: Literal["16gb", "24gb"] = "16gb"

    ollama_base_url: str = "http://127.0.0.1:11434/v1"
    mlx_base_url: str = "http://127.0.0.1:8080/v1"
    ollama_context_length: int = Field(default=8192, ge=1)
    chat_request_timeout: int = Field(default=180, ge=10, le=240)

    llm_profile_fast: str = DEFAULT_LOCAL_CHAT_MODEL
    llm_profile_reasoning: str = DEFAULT_LOCAL_CHAT_MODEL

    review_amount_threshold: Decimal = Field(default=Decimal("100000"))

    @field_validator("llm_profile_fast", "llm_profile_reasoning")
    @classmethod
    def validate_model_allowlist(cls, value: str) -> str:
        """Reject any model outside the approved US/EU/JP allowlist."""
        if value not in ALLOWED_CHAT_MODELS:
            msg = f"Model '{value}' is not permitted by ALLOWED_CHAT_MODELS."
            raise ValueError(msg)
        return value

    @model_validator(mode="after")
    def validate_runtime_constraints(self) -> Self:
        """Enforce RAM profile limits and loopback-only URLs for local providers."""
        max_ctx = RAM_PROFILE_MAX_CONTEXT[self.local_ram_profile]
        if self.ollama_context_length > max_ctx:
            msg = (
                f"OLLAMA_CONTEXT_LENGTH ({self.ollama_context_length}) exceeds "
                f"maximum {max_ctx} for LOCAL_RAM_PROFILE={self.local_ram_profile}."
            )
            raise ValueError(msg)

        profiles = (self.llm_profile_fast, self.llm_profile_reasoning)
        local_models = {spec for spec in profiles if _provider_of(spec) in LOCAL_PROVIDERS}
        if self.local_ram_profile == "16gb" and len(local_models) > 1:
            msg = (
                "LOCAL_RAM_PROFILE=16gb requires fast and reasoning profiles to use "
                "a single local model."
            )
            raise ValueError(msg)

        local_providers = {_provider_of(spec) for spec in local_models}
        if "ollama" in local_providers:
            _validate_loopback_url(self.ollama_base_url, "OLLAMA_BASE_URL")
        if "mlx" in local_providers:
            _validate_loopback_url(self.mlx_base_url, "MLX_BASE_URL")

        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings."""
    return Settings()
