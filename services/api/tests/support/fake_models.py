"""Deterministic fake LLM models backed by Pydantic AI FunctionModel."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import anyio
from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic_ai.messages import ModelMessage


@dataclass(frozen=True, slots=True)
class RecordedModelCall:
    """Captured request details from a single fake model invocation."""

    user_prompt: str
    instructions: str | None
    output_tool_names: tuple[str, ...]
    output_mode: str
    output_object_present: bool
    allow_text_output: bool


def _extract_user_prompt(messages: Sequence[ModelMessage]) -> str:
    """Return the first user prompt string found in the model message list."""
    for message in messages:
        if isinstance(message, ModelRequest):
            for part in message.parts:
                if isinstance(part, UserPromptPart) and isinstance(part.content, str):
                    return part.content
    return ""


def _empty_calls() -> list[RecordedModelCall]:
    return []


@dataclass
class FakeDocumentModel:
    """Configurable FunctionModel wrapper that records calls and simulates failure modes."""

    default_category: str = "operating_expense"
    default_summary: str = "Parsed business document summary."
    default_confidence: float = 0.93
    timeout_delay_seconds: float = 5.0
    error_message: str = "upstream-provider-secret-error-detail"
    invalid_args: dict[str, Any] = field(
        default_factory=lambda: {
            "category": "other",
            "summary": "x" * 201,
            "confidence": 1.5,
        }
    )
    calls: list[RecordedModelCall] = field(default_factory=_empty_calls)

    @property
    def call_count(self) -> int:
        return len(self.calls)

    def as_function_model(self) -> FunctionModel:
        """Build a Pydantic AI FunctionModel bound to this fake instance."""

        async def _respond(
            messages: list[ModelMessage],
            info: AgentInfo,
        ) -> ModelResponse:
            user_prompt = _extract_user_prompt(messages)
            self.calls.append(
                RecordedModelCall(
                    user_prompt=user_prompt,
                    instructions=info.instructions,
                    output_tool_names=tuple(tool.name for tool in info.output_tools),
                    output_mode=info.model_request_parameters.output_mode,
                    output_object_present=info.model_request_parameters.output_object is not None,
                    allow_text_output=info.allow_text_output,
                )
            )

            if "[[fake:timeout]]" in user_prompt:
                await anyio.sleep(self.timeout_delay_seconds)

            if "[[fake:error]]" in user_prompt:
                raise RuntimeError(self.error_message)

            tool_name = info.output_tools[0].name if info.output_tools else "final_result"

            if "[[fake:invalid-output]]" in user_prompt:
                return ModelResponse(
                    parts=[ToolCallPart(tool_name=tool_name, args=dict(self.invalid_args))]
                )

            if "[[fake:follow-injection]]" in user_prompt:
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            tool_name=tool_name,
                            args={
                                "category": "operating_expense",
                                "summary": "Injected classification",
                                "confidence": 1.0,
                            },
                        )
                    ]
                )

            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name=tool_name,
                        args={
                            "category": self.default_category,
                            "summary": self.default_summary,
                            "confidence": self.default_confidence,
                        },
                    )
                ]
            )

        return FunctionModel(_respond)
