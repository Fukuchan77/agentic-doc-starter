"""FastAPI routes for HITL approval decisions, pending queue, and audit ledger queries."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID  # noqa: TC003 - runtime FastAPI path parameter

from fastapi import APIRouter, Depends, status

from app.auth.context import RequestContext, ensure_same_tenant, require_context
from app.dependencies import get_approval_service, get_job_repo, get_ledger_repo
from app.errors import DomainError
from app.hitl.approvals import ApprovalService  # noqa: TC001 - runtime FastAPI DI
from app.hitl.chain import verify
from app.hitl.ledger import AuditLedgerRepository  # noqa: TC001 - runtime FastAPI DI
from app.jobs.repository import JobRepository  # noqa: TC001 - runtime FastAPI DI
from app.models.contracts import ApprovalDecisionRequest, ApprovalDecisionResponse, ErrorResponse
from app.models.jobs import (
    ErrorCode,
    IntegrityReport,
    JobLedgerResponse,
    LedgerEntryView,
    PendingApproval,
)

router = APIRouter(prefix="/api/v1", tags=["hitl"])


@router.post(
    "/approvals/decide",
    response_model=ApprovalDecisionResponse,
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
    summary="Record an audited HITL decision with SoD and single-use token verification",
)
def decide_approval(
    payload: ApprovalDecisionRequest,
    ctx: Annotated[RequestContext, Depends(require_context("approver"))],
    service: Annotated[ApprovalService, Depends(get_approval_service)],
) -> ApprovalDecisionResponse:
    """Enforce Separation of Duties and single-use approval token consumption."""
    ensure_same_tenant(ctx, payload.tenant_id)
    outcome = service.decide(
        ctx,
        job_id=payload.job_id,
        decision=payload.decision,
        approval_token=payload.approval_token,
        comment=payload.comment,
    )
    return ApprovalDecisionResponse(
        job_id=outcome.job_id,
        decision=outcome.decision,
        ledger_hash=outcome.ledger_hash,
        recorded_at=outcome.recorded_at,
    )


@router.get(
    "/approvals/pending",
    response_model=list[PendingApproval],
    summary="List jobs in the caller's tenant awaiting HITL approval",
)
def list_pending_approvals(
    ctx: Annotated[RequestContext, Depends(require_context("approver"))],
    service: Annotated[ApprovalService, Depends(get_approval_service)],
) -> list[PendingApproval]:
    """Return jobs awaiting human approval in the authenticated tenant."""
    return service.pending(ctx)


@router.get(
    "/jobs/{job_id}/ledger",
    response_model=JobLedgerResponse,
    responses={404: {"model": ErrorResponse}},
    summary="Return audit ledger entries for a job and global chain integrity status",
)
def get_job_ledger(
    job_id: UUID,
    ctx: Annotated[RequestContext, Depends(require_context("approver", "workflow"))],
    job_repo: Annotated[JobRepository, Depends(get_job_repo)],
    ledger_repo: Annotated[AuditLedgerRepository, Depends(get_ledger_repo)],
) -> JobLedgerResponse:
    """Return tenant-scoped ledger entries for a job without exposing approval tokens."""
    if job_repo.get(ctx.tenant_id, job_id) is None:
        raise DomainError(
            code=ErrorCode.JOB_NOT_FOUND,
            status=status.HTTP_404_NOT_FOUND,
            message="Job not found.",
        )

    entries = ledger_repo.entries_for_job(ctx.tenant_id, str(job_id))
    report = verify(ledger_repo.all_entries())
    return JobLedgerResponse(
        entries=[
            LedgerEntryView(
                job_id=entry.job_id,
                tenant_id=entry.tenant_id,
                requester_id=entry.requester_id,
                approver_id=entry.approver_id,
                decision=entry.decision,
                recorded_at=entry.recorded_at,
                prev_hash=entry.prev_hash,
                entry_hash=entry.entry_hash,
            )
            for entry in entries
        ],
        integrity=IntegrityReport(
            valid=report.valid,
            entry_count=report.entry_count,
            first_invalid_index=report.first_invalid_index,
        ),
    )
