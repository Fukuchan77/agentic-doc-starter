"""Pydantic v2 contract models exported as OpenAPI 3.1 and SSE JSON Schema."""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, PlainSerializer, TypeAdapter

# At most 15 integer and 4 fraction digits, so sums stay exact: Decimal arithmetic rounds
# at 28 significant digits. [0-9] rather than \d, which also matches full-width digits.
_MONEY_PATTERN = r"^-?[0-9]{1,15}(\.[0-9]{1,4})?$"
_MONEY_RE = re.compile(_MONEY_PATTERN)

DecimalString = Annotated[str, Field(pattern=_MONEY_PATTERN)]


def _require_decimal_string(value: object) -> object:
    """Reject numbers, exponent notation, and oversized amounts before Decimal coercion."""
    text = format(value, "f") if isinstance(value, Decimal) else value
    if isinstance(text, str) and _MONEY_RE.fullmatch(text):
        return value
    msg = "Amount must be a plain decimal string with at most 15 integer and 4 fraction digits."
    raise ValueError(msg)


# Serialize Decimal as JSON string to prevent IEEE 754 precision loss in JS/TS.
# Input is a plain decimal string only: JSON numbers and exponent notation are rejected.
MoneyStr = Annotated[
    Decimal,
    BeforeValidator(_require_decimal_string, json_schema_input_type=DecimalString),
    PlainSerializer(lambda v: format(v, "f"), return_type=DecimalString, when_used="json"),
]


class ValidationIssue(BaseModel):
    """Sanitized validation error entry with field location and reason only."""

    model_config = ConfigDict(frozen=True)

    loc: list[str | int]
    msg: str
    type: str


class ErrorResponse(BaseModel):
    """Structured HTTP error response returned by Agent API."""

    model_config = ConfigDict(frozen=True)

    code: str
    message: str
    issues: list[ValidationIssue] | None = None


class EvidenceBoundingBox(BaseModel):
    """Normalized coordinate box extracted by Docling for document highlighting."""

    model_config = ConfigDict(frozen=True)

    page_number: int = Field(ge=1)
    x0: float = Field(ge=0.0, le=1.0)
    y0: float = Field(ge=0.0, le=1.0)
    x1: float = Field(ge=0.0, le=1.0)
    y1: float = Field(ge=0.0, le=1.0)
    snippet: str = Field(max_length=500)


class DeterministicCheck(BaseModel):
    """Outcome of a deterministic rule check (totals, tax, thresholds, master data)."""

    model_config = ConfigDict(frozen=True)

    rule_code: str = Field(examples=["AMOUNT_TOTAL_MATCH", "APPROVAL_THRESHOLD"])
    status: Literal["pass", "warning", "block"]
    message: str


class AnalyzeDocumentRequest(BaseModel):
    """Input payload sent to services/api after Docling parsing."""

    model_config = ConfigDict(frozen=True)

    job_id: UUID
    tenant_id: str = Field(min_length=1)
    document_text: str = Field(min_length=1, max_length=200_000)
    subtotal_amount: MoneyStr
    tax_amount: MoneyStr
    total_amount: MoneyStr
    evidence_refs: list[EvidenceBoundingBox] = Field(min_length=1)


class DocumentProposal(BaseModel):
    """Structured AI proposal combined with deterministic checks and HITL routing."""

    model_config = ConfigDict(frozen=True)

    job_id: UUID
    category: Literal["capital_expense", "operating_expense", "manual_review"]
    subtotal_amount: MoneyStr
    tax_amount: MoneyStr
    total_amount: MoneyStr
    summary: str = Field(max_length=200)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_refs: list[EvidenceBoundingBox] = Field(min_length=1)
    deterministic_checks: list[DeterministicCheck]
    requires_hitl: bool


class ApprovalDecisionRequest(BaseModel):
    """HITL approval or rejection command enforcing Separation of Duties."""

    model_config = ConfigDict(frozen=True)

    job_id: UUID
    tenant_id: str = Field(min_length=1)
    requester_id: str = Field(min_length=1)
    approver_id: str = Field(min_length=1)
    decision: Literal["approved", "rejected"]
    approval_token: str = Field(min_length=16)
    comment: str | None = Field(default=None, max_length=1000)


class ApprovalDecisionResponse(BaseModel):
    """Tamper-evident audit record returned after recording a HITL decision."""

    model_config = ConfigDict(frozen=True)

    job_id: UUID
    decision: Literal["approved", "rejected"]
    ledger_hash: str
    recorded_at: datetime


class StepStartedSseEvent(BaseModel):
    """SSE progress event emitted when a workflow step starts."""

    model_config = ConfigDict(frozen=True)

    type: Literal["step_started"] = "step_started"
    job_id: UUID
    step: Literal["parse", "analyze", "await_approval", "commit"]
    timestamp: datetime


class ApprovalRequiredSseEvent(BaseModel):
    """SSE event emitted when HITL review is required."""

    model_config = ConfigDict(frozen=True)

    type: Literal["approval_required"] = "approval_required"
    job_id: UUID
    reason: str
    timestamp: datetime


class CompletedSseEvent(BaseModel):
    """SSE terminal event emitted on successful completion."""

    model_config = ConfigDict(frozen=True)

    type: Literal["completed"] = "completed"
    job_id: UUID
    timestamp: datetime


class FailedSseEvent(BaseModel):
    """SSE terminal event emitted when a workflow fails."""

    model_config = ConfigDict(frozen=True)

    type: Literal["failed"] = "failed"
    job_id: UUID
    code: str
    message: str
    timestamp: datetime


SseEventUnion = Annotated[
    StepStartedSseEvent | ApprovalRequiredSseEvent | CompletedSseEvent | FailedSseEvent,
    Field(discriminator="type"),
]

SSE_EVENT_ADAPTER: TypeAdapter[SseEventUnion] = TypeAdapter(SseEventUnion)
