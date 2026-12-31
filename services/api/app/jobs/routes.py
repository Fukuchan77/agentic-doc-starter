"""FastAPI routes for job registration, dispatch marking, status, and commit."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Annotated
from uuid import UUID  # noqa: TC003 - runtime FastAPI path parameter

from fastapi import APIRouter, Depends, Header, Response, status

from app.auth.context import RequestContext, ensure_same_tenant, require_context
from app.dependencies import get_job_repo, get_ledger_repo
from app.errors import DomainError
from app.hitl.ledger import AuditLedgerRepository  # noqa: TC001 - runtime FastAPI DI
from app.jobs.repository import JobRepository  # noqa: TC001 - runtime FastAPI DI
from app.models.contracts import ErrorResponse
from app.models.jobs import (
    CommitResponse,
    ErrorCode,
    JobDecisionView,
    JobStatus,
    JobStatusResponse,
    RegisterJobRequest,
    RegisterJobResponse,
    StatusUpdateRequest,
)

if TYPE_CHECKING:
    from app.jobs.repository import JobRecord

_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


def _to_status_response(record: JobRecord) -> JobStatusResponse:
    decision_view = (
        JobDecisionView(
            approver_id=record.decision.approver_id,
            decision=record.decision.decision,
            recorded_at=record.decision.recorded_at,
        )
        if record.decision is not None
        else None
    )
    return JobStatusResponse(
        job_id=record.job_id,
        status=record.status,
        failure=record.failure,
        requires_hitl=record.proposal.requires_hitl if record.proposal is not None else None,
        decision=decision_view,
        awaiting_since=record.awaiting_since,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


@router.post(
    "",
    response_model=RegisterJobResponse,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"model": RegisterJobResponse}, 409: {"model": ErrorResponse}},
    summary="Register a new document review job idempotently",
)
def register_job(
    payload: RegisterJobRequest,
    response: Response,
    ctx: Annotated[RequestContext, Depends(require_context("requester"))],
    job_repo: Annotated[JobRepository, Depends(get_job_repo)],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
) -> RegisterJobResponse:
    """Register a job keyed by (tenant_id, requester_id, Idempotency-Key)."""
    ensure_same_tenant(ctx, payload.tenant_id)
    if not _IDEMPOTENCY_KEY_RE.fullmatch(idempotency_key):
        raise DomainError(
            code=ErrorCode.VALIDATION_FAILED,
            status=status.HTTP_422_UNPROCESSABLE_CONTENT,
            message="Idempotency-Key must match ^[A-Za-z0-9_-]{8,128}$.",
        )

    result = job_repo.register(
        job_id=payload.job_id,
        tenant_id=ctx.tenant_id,
        requester_id=ctx.actor_id,
        idempotency_key=idempotency_key,
        document_sha256=payload.document_sha256,
        document_blob_uri=payload.document_blob_uri,
        subtotal_amount=payload.subtotal_amount,
        tax_amount=payload.tax_amount,
        total_amount=payload.total_amount,
    )
    response.status_code = status.HTTP_201_CREATED if result.created else status.HTTP_200_OK
    return RegisterJobResponse(
        job_id=result.job_id,
        created=result.created,
        dispatched=result.dispatched,
    )


@router.post(
    "/{job_id}/dispatched",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"model": ErrorResponse}},
    summary="Mark a job as dispatched to the workflow engine",
)
def mark_job_dispatched(
    job_id: UUID,
    ctx: Annotated[RequestContext, Depends(require_context("requester"))],
    job_repo: Annotated[JobRepository, Depends(get_job_repo)],
) -> Response:
    """Mark a job owned by the requesting actor as dispatched."""
    updated = job_repo.mark_dispatched(ctx.tenant_id, ctx.actor_id, job_id)
    if not updated:
        raise DomainError(
            code=ErrorCode.JOB_NOT_FOUND,
            status=status.HTTP_404_NOT_FOUND,
            message="Job not found.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{job_id}",
    response_model=JobStatusResponse,
    responses={404: {"model": ErrorResponse}},
    summary="Get job status without exposing approval tokens",
)
def get_job(
    job_id: UUID,
    ctx: Annotated[RequestContext, Depends(require_context("requester", "approver", "workflow"))],
    job_repo: Annotated[JobRepository, Depends(get_job_repo)],
) -> JobStatusResponse:
    """Return the tenant-scoped status view of a job."""
    record = job_repo.get(ctx.tenant_id, job_id)
    if record is None:
        raise DomainError(
            code=ErrorCode.JOB_NOT_FOUND,
            status=status.HTTP_404_NOT_FOUND,
            message="Job not found.",
        )
    return _to_status_response(record)


@router.post(
    "/{job_id}/status",
    response_model=JobStatusResponse,
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
    summary="Advance a job to a new lifecycle state",
)
def update_job_status(
    job_id: UUID,
    payload: StatusUpdateRequest,
    ctx: Annotated[RequestContext, Depends(require_context("workflow"))],
    job_repo: Annotated[JobRepository, Depends(get_job_repo)],
    ledger_repo: Annotated[AuditLedgerRepository, Depends(get_ledger_repo)],
) -> JobStatusResponse:
    """Validate and apply a workflow-driven job status transition."""
    if payload.status == JobStatus.COMPLETED:
        raise DomainError(
            code=ErrorCode.INVALID_STATUS_TRANSITION,
            status=status.HTTP_409_CONFLICT,
            message="completed status can only be set via the commit endpoint.",
        )
    if payload.status == JobStatus.FAILED and payload.failure is None:
        raise DomainError(
            code=ErrorCode.VALIDATION_FAILED,
            status=status.HTTP_422_UNPROCESSABLE_CONTENT,
            message="failure details are required when transitioning to failed.",
        )
    if payload.status == JobStatus.REJECTED:
        entries = ledger_repo.entries_for_job(ctx.tenant_id, str(job_id))
        if not any(entry.decision == "rejected" for entry in entries):
            raise DomainError(
                code=ErrorCode.JOB_NOT_READY,
                status=status.HTTP_409_CONFLICT,
                message="A rejected ledger entry is required before marking a job rejected.",
            )

    record = job_repo.transition(
        ctx.tenant_id,
        job_id,
        payload.status,
        failure=payload.failure,
    )
    return _to_status_response(record)


@router.post(
    "/{job_id}/commit",
    response_model=CommitResponse,
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
    summary="Commit an approved job at most once",
)
def commit_job(
    job_id: UUID,
    ctx: Annotated[RequestContext, Depends(require_context("workflow"))],
    job_repo: Annotated[JobRepository, Depends(get_job_repo)],
    ledger_repo: Annotated[AuditLedgerRepository, Depends(get_ledger_repo)],
) -> CommitResponse:
    """Commit an awaiting job after verifying an approved ledger entry exists."""
    record = job_repo.get(ctx.tenant_id, job_id)
    if record is None:
        raise DomainError(
            code=ErrorCode.JOB_NOT_FOUND,
            status=status.HTTP_404_NOT_FOUND,
            message="Job not found.",
        )
    if record.proposal is None:
        raise DomainError(
            code=ErrorCode.JOB_NOT_READY,
            status=status.HTTP_409_CONFLICT,
            message="Job proposal has not been generated yet.",
        )
    entries = ledger_repo.entries_for_job(ctx.tenant_id, str(job_id))
    if not any(entry.decision == "approved" for entry in entries):
        raise DomainError(
            code=ErrorCode.JOB_NOT_READY,
            status=status.HTTP_409_CONFLICT,
            message="An approved ledger entry is required before committing a job.",
        )

    result = job_repo.commit(ctx.tenant_id, job_id)
    return CommitResponse(
        job_id=result.job_id,
        committed_at=result.committed_at,
        created=result.created,
    )
