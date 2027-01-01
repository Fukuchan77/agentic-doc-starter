"""Job lifecycle, status, approval queue, ledger view, and commit contract models."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.contracts import DocumentProposal, MoneyStr

IdempotencyKey = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{8,128}$")]
DocumentSha256 = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class JobStatus(StrEnum):
    """Lifecycle states of a document review job."""

    QUEUED = "queued"
    PARSING = "parsing"
    ANALYZING = "analyzing"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    REJECTED = "rejected"
    EXPIRED = "expired"
    FAILED = "failed"


class FailureCode(StrEnum):
    """Machine-readable codes explaining why a job terminated in failure."""

    DOCUMENT_HASH_MISMATCH = "DOCUMENT_HASH_MISMATCH"
    EVIDENCE_UNAVAILABLE = "EVIDENCE_UNAVAILABLE"
    DOCUMENT_TEXT_TOO_LONG = "DOCUMENT_TEXT_TOO_LONG"
    DOCUMENT_PARSE_FAILED = "DOCUMENT_PARSE_FAILED"
    DOCUMENT_UNAVAILABLE = "DOCUMENT_UNAVAILABLE"
    ANALYSIS_REJECTED = "ANALYSIS_REJECTED"
    LEDGER_ENTRY_MISSING = "LEDGER_ENTRY_MISSING"
    STEP_RETRIES_EXHAUSTED = "STEP_RETRIES_EXHAUSTED"


class ErrorCode(StrEnum):
    """Machine-readable HTTP error codes returned by Agent API."""

    UNAUTHENTICATED = "UNAUTHENTICATED"
    FORBIDDEN_ROLE = "FORBIDDEN_ROLE"
    TENANT_MISMATCH = "TENANT_MISMATCH"
    JOB_NOT_FOUND = "JOB_NOT_FOUND"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    INVALID_STATUS_TRANSITION = "INVALID_STATUS_TRANSITION"
    SEPARATION_OF_DUTIES_VIOLATION = "SEPARATION_OF_DUTIES_VIOLATION"
    ALREADY_DECIDED = "ALREADY_DECIDED"
    APPROVAL_TOKEN_REPLAYED = "APPROVAL_TOKEN_REPLAYED"  # noqa: S105
    APPROVAL_TOKEN_INVALID = "APPROVAL_TOKEN_INVALID"  # noqa: S105
    JOB_NOT_AWAITING_APPROVAL = "JOB_NOT_AWAITING_APPROVAL"
    JOB_NOT_READY = "JOB_NOT_READY"
    IDEMPOTENCY_KEY_REUSED = "IDEMPOTENCY_KEY_REUSED"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class JobFailure(BaseModel):
    """Failure details recorded when a job transitions to failed."""

    model_config = ConfigDict(frozen=True)

    code: FailureCode
    message: str = Field(max_length=500)


class RegisterJobRequest(BaseModel):
    """Payload for registering a newly submitted document review job."""

    model_config = ConfigDict(frozen=True)

    job_id: UUID
    tenant_id: str = Field(min_length=1)
    document_sha256: DocumentSha256
    document_blob_uri: str = Field(min_length=1)
    subtotal_amount: MoneyStr
    tax_amount: MoneyStr
    total_amount: MoneyStr


class RegisterJobResponse(BaseModel):
    """Response returned after registering or deduplicating a job."""

    model_config = ConfigDict(frozen=True)

    job_id: UUID
    created: bool
    dispatched: bool


class JobDecisionView(BaseModel):
    """Read-only summary of a recorded HITL decision on a job."""

    model_config = ConfigDict(frozen=True)

    approver_id: str
    decision: Literal["approved", "rejected"]
    recorded_at: datetime


class JobStatusResponse(BaseModel):
    """Public status view of a job without exposing approval tokens."""

    model_config = ConfigDict(frozen=True)

    job_id: UUID
    status: JobStatus
    failure: JobFailure | None = None
    requires_hitl: bool | None = None
    decision: JobDecisionView | None = None
    awaiting_since: datetime | None = None
    created_at: datetime
    updated_at: datetime


class StatusUpdateRequest(BaseModel):
    """Workflow command to advance a job to a new lifecycle state."""

    model_config = ConfigDict(frozen=True)

    status: JobStatus
    failure: JobFailure | None = None


class PendingApproval(BaseModel):
    """Item returned to approvers listing jobs awaiting human decision."""

    model_config = ConfigDict(frozen=True)

    job_id: UUID
    requester_id: str
    proposal: DocumentProposal
    approval_token: str
    awaiting_since: datetime
    is_own_job: bool


class LedgerEntryView(BaseModel):
    """Serialized view of a tamper-evident audit ledger entry."""

    model_config = ConfigDict(frozen=True)

    job_id: str
    tenant_id: str
    requester_id: str
    approver_id: str
    decision: Literal["approved", "rejected"]
    recorded_at: datetime
    prev_hash: str
    entry_hash: str


class IntegrityReport(BaseModel):
    """Result of verifying the hash chain across the audit ledger."""

    model_config = ConfigDict(frozen=True)

    valid: bool
    entry_count: int = Field(ge=0)
    first_invalid_index: int | None = None


class JobLedgerResponse(BaseModel):
    """Audit ledger entries for a job paired with global chain integrity status."""

    model_config = ConfigDict(frozen=True)

    entries: list[LedgerEntryView]
    integrity: IntegrityReport


class CommitResponse(BaseModel):
    """Idempotent commit result recorded once an approved job completes."""

    model_config = ConfigDict(frozen=True)

    job_id: UUID
    committed_at: datetime
    created: bool
