"""Structured assessment and failure types produced by document analysis."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

AnalysisFailureReason = Literal[
    "timeout",
    "provider_error",
    "invalid_output",
    "context_budget_exceeded",
]


class LlmAssessment(BaseModel):
    """Structured classification produced by the LLM analyzer."""

    model_config = ConfigDict(frozen=True)

    category: Literal["capital_expense", "operating_expense", "manual_review"]
    summary: str = Field(max_length=200)
    confidence: float = Field(ge=0.0, le=1.0)


@dataclass(frozen=True, slots=True)
class AnalysisFailure:
    """Non-throwing failure record when LLM analysis cannot produce a valid assessment."""

    reason: AnalysisFailureReason
    detail: str = ""


type AnalysisOutcome = LlmAssessment | AnalysisFailure
