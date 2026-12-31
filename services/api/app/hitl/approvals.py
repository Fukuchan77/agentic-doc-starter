"""HITL approval service enforcing SoD, single-use tokens, and atomic ledger appends."""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from app.errors import DomainError
from app.hitl.ledger import AuditLedgerRepository, LedgerDraft
from app.models.jobs import ErrorCode, JobStatus, PendingApproval

if TYPE_CHECKING:
    from datetime import datetime
    from uuid import UUID

    from app.auth.context import RequestContext
    from app.jobs.repository import JobRepository


@dataclass(frozen=True, slots=True)
class ApprovalOutcome:
    """Result returned after a HITL decision is atomically recorded."""

    job_id: UUID
    decision: Literal["approved", "rejected"]
    ledger_hash: str
    recorded_at: datetime


class ApprovalService:
    """Coordinates job locking, SoD checks, constant-time token checks, and ledger writes."""

    def __init__(
        self,
        *,
        job_repo: JobRepository,
        ledger_repo: AuditLedgerRepository,
    ) -> None:
        self._jobs = job_repo
        self._ledger = ledger_repo

    def decide(
        self,
        ctx: RequestContext,
        *,
        job_id: UUID,
        decision: Literal["approved", "rejected"],
        approval_token: str,
        comment: str | None = None,
    ) -> ApprovalOutcome:
        """Record an approval or rejection decision under the job's exclusive lock."""
        with self._jobs.locked(ctx.tenant_id, job_id) as handle:
            if handle is None:
                raise DomainError(
                    code=ErrorCode.JOB_NOT_FOUND,
                    status=404,
                    message="Job not found.",
                )

            record = handle.record
            if ctx.actor_id == record.requester_id:
                raise DomainError(
                    code=ErrorCode.SEPARATION_OF_DUTIES_VIOLATION,
                    status=403,
                    message="Requester cannot approve their own job.",
                )

            # compare_digest accepts str only when it is ASCII; the caller's token may not be.
            token_matches = record.approval_token is not None and hmac.compare_digest(
                record.approval_token.encode(),
                approval_token.encode("utf-8", "surrogatepass"),
            )

            if record.decision is not None or record.token_consumed:
                if token_matches:
                    raise DomainError(
                        code=ErrorCode.APPROVAL_TOKEN_REPLAYED,
                        status=409,
                        message="Approval token was already used.",
                    )
                raise DomainError(
                    code=ErrorCode.ALREADY_DECIDED,
                    status=409,
                    message="Job already has a recorded decision.",
                )

            if record.status != JobStatus.AWAITING_APPROVAL:
                raise DomainError(
                    code=ErrorCode.JOB_NOT_AWAITING_APPROVAL,
                    status=409,
                    message="Job is not awaiting approval.",
                )

            if not token_matches:
                raise DomainError(
                    code=ErrorCode.APPROVAL_TOKEN_INVALID,
                    status=403,
                    message="Approval token is invalid.",
                )

            entry = self._ledger.append(
                LedgerDraft(
                    job_id=str(record.job_id),
                    tenant_id=record.tenant_id,
                    requester_id=record.requester_id,
                    approver_id=ctx.actor_id,
                    decision=decision,
                )
            )
            handle.record_decision(
                approver_id=ctx.actor_id,
                decision=decision,
                comment=comment,
                ledger_hash=entry.entry_hash,
                recorded_at=entry.recorded_at,
            )
            return ApprovalOutcome(
                job_id=record.job_id,
                decision=entry.decision,
                ledger_hash=entry.entry_hash,
                recorded_at=entry.recorded_at,
            )

    def pending(self, ctx: RequestContext) -> list[PendingApproval]:
        """List jobs in the caller's tenant awaiting human approval."""
        items: list[PendingApproval] = []
        for record in self._jobs.list_awaiting(ctx.tenant_id):
            if (
                record.proposal is None
                or record.approval_token is None
                or record.awaiting_since is None
            ):
                continue
            items.append(
                PendingApproval(
                    job_id=record.job_id,
                    requester_id=record.requester_id,
                    proposal=record.proposal,
                    approval_token=record.approval_token,
                    awaiting_since=record.awaiting_since,
                    is_own_job=record.requester_id == ctx.actor_id,
                )
            )
        return items
