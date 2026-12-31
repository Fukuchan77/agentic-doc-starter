"""Multi-LLM factory using ToolOutput for Ollama/MLX compatibility.

Confirmed on 2026-12-30: Ollama 0.40.26 returns HTTP 400 for a local Granite model when
response_format and tool definitions are combined. Wrapping structured outputs in
`ToolOutput` ensures consistent execution across Ollama, MLX, Azure, and Anthropic.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel
from pydantic_ai import Agent, ToolOutput
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from app.config.settings import Settings


def resolve_model_spec(settings: Settings, profile: Literal["fast", "reasoning"]) -> str:
    """Resolve the allowlisted provider:model specification for a logical profile.

    The allowlist is checked again here because `model_copy` and `model_construct`
    build a Settings object without running its validators.
    """
    spec = settings.llm_profile_fast if profile == "fast" else settings.llm_profile_reasoning
    return Settings.validate_model_allowlist(spec)


def build_pydantic_model(
    settings: Settings, profile: Literal["fast", "reasoning"]
) -> OpenAIChatModel | str:
    """Build a Pydantic AI model instance from the configured logical profile."""
    spec = resolve_model_spec(settings, profile)
    provider, _, model_name = spec.partition(":")

    if provider == "ollama":
        return OpenAIChatModel(
            model_name=model_name,
            provider=OpenAIProvider(base_url=settings.ollama_base_url, api_key="ollama-local"),
        )
    if provider == "mlx":
        return OpenAIChatModel(
            model_name=model_name,
            provider=OpenAIProvider(base_url=settings.mlx_base_url, api_key="mlx-local"),
        )
    # Cloud providers (azure:, anthropic:, google:) follow Pydantic AI native specs.
    return spec


def build_tool_output_agent[TOutput: BaseModel](
    *,
    settings: Settings,
    profile: Literal["fast", "reasoning"],
    output_type: type[TOutput],
    instructions: str,
) -> Agent[None, TOutput]:
    """Create a Pydantic AI agent using ToolOutput and role-separated instructions."""
    model = build_pydantic_model(settings, profile)
    return Agent(
        model=model,
        output_type=ToolOutput(output_type, name="final_result"),
        instructions=instructions,
    )
