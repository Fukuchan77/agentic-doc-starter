"""Multi-LLM factory using ToolOutput for Ollama/MLX compatibility.

Confirmed on 2026-12-30: Ollama 0.40.26 returns HTTP 400 for a local Granite model when
response_format and tool definitions are combined. Wrapping structured outputs in
`ToolOutput` ensures consistent execution across Ollama, MLX, Azure, and Anthropic.
"""

from __future__ import annotations

from typing import Literal, Protocol

import pydantic_ai
from pydantic import BaseModel, ValidationError
from pydantic_ai import Agent, ToolOutput
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIChatModelSettings
from pydantic_ai.providers.openai import OpenAIProvider

from app.config.settings import Settings

# The first agent run prints a banner, which then checks info.pydantic.dev for new releases
# once a day. This application must not send data outside, so switch both off.
pydantic_ai.BANNER_ENABLED = False

type LlmModel = Model

# After a long thinking phase the local Granite model can wrap its tool call in `<tools>`
# instead of `<tool_call>`. mlx-lm then returns plain text and the structured output is lost.
MLX_MODEL_SETTINGS = OpenAIChatModelSettings(
    extra_body={"chat_template_kwargs": {"enable_thinking": False}}
)

# What an agent run raises when the model's output cannot be turned into the output type.
INVALID_OUTPUT_ERRORS: tuple[type[Exception], ...] = (UnexpectedModelBehavior, ValidationError)


class StructuredRunResult[TOutput: BaseModel](Protocol):
    """Minimal result protocol carrying the validated structured output."""

    @property
    def output(self) -> TOutput:
        """Return the validated structured output."""
        ...


class StructuredAgent[TOutput: BaseModel](Protocol):
    """Minimal agent protocol returned by build_tool_output_agent."""

    async def run(self, user_prompt: str) -> StructuredRunResult[TOutput]:
        """Run the agent against a user prompt and return its structured result."""
        ...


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
            settings=MLX_MODEL_SETTINGS,
        )
    # Cloud providers (azure:, anthropic:, google:) follow Pydantic AI native specs.
    return spec


def build_tool_output_agent[TOutput: BaseModel](
    *,
    settings: Settings,
    profile: Literal["fast", "reasoning"],
    output_type: type[TOutput],
    instructions: str,
    model: Model | None = None,
) -> Agent[None, TOutput]:
    """Create a Pydantic AI agent using ToolOutput and role-separated instructions."""
    resolve_model_spec(settings, profile)
    resolved_model: Model | str = (
        model if model is not None else build_pydantic_model(settings, profile)
    )
    return Agent(
        model=resolved_model,
        output_type=ToolOutput(output_type, name="final_result"),
        instructions=instructions,
    )
