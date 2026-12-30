"""Application settings and US/EU/JP model allowlist for services/api."""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ALLOWED_CHAT_MODELS: frozenset[str] = frozenset(
    {
        "ollama:granite4.2:8b",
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


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["local", "staging", "production"] = "local"
    ollama_base_url: str = "http://127.0.0.1:11434/v1"
    mlx_base_url: str = "http://127.0.0.1:8080/v1"
    chat_request_timeout: int = Field(default=180, ge=10, le=600)

    llm_profile_fast: str = "ollama:granite4.2:8b"
    llm_profile_reasoning: str = "ollama:granite4.2:8b"

    hitl_confidence_threshold: float = Field(default=0.90, ge=0.0, le=1.0)
    review_amount_threshold: Decimal = Field(default=Decimal("100000"))

    @field_validator("llm_profile_fast", "llm_profile_reasoning")
    @classmethod
    def validate_model_allowlist(cls, value: str) -> str:
        """Reject any model outside the approved US/EU/JP allowlist."""
        if value not in ALLOWED_CHAT_MODELS:
            msg = f"Model '{value}' is not permitted by ALLOWED_CHAT_MODELS."
            raise ValueError(msg)
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings."""
    return Settings()
