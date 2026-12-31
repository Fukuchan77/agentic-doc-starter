"""FastAPI dependency providers backed by per-application state."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import Request  # noqa: TC002 - evaluated at runtime by FastAPI dependency injection

if TYPE_CHECKING:
    from app.auth.guard import AccessGuard
    from app.config.settings import Settings
    from app.hitl.approvals import ApprovalService
    from app.hitl.ledger import AuditLedgerRepository
    from app.jobs.repository import JobRepository
    from app.proposals.service import ProposalService


def get_settings(request: Request) -> Settings:
    """Return the Settings instance bound to the current application."""
    settings: Settings = request.app.state.settings
    return settings


def get_access_guard(request: Request) -> AccessGuard:
    """Return the AccessGuard instance bound to the current application."""
    guard: AccessGuard = request.app.state.access_guard
    return guard


def get_ledger_repo(request: Request) -> AuditLedgerRepository:
    """Return the append-only audit ledger repository bound to the current application."""
    repo: AuditLedgerRepository = request.app.state.ledger_repo
    return repo


def get_job_repo(request: Request) -> JobRepository:
    """Return the job repository bound to the current application."""
    repo: JobRepository = request.app.state.job_repo
    return repo


def get_proposal_service(request: Request) -> ProposalService:
    """Return the proposal service bound to the current application."""
    service: ProposalService = request.app.state.proposal_service
    return service


def get_approval_service(request: Request) -> ApprovalService:
    """Return the approval service bound to the current application."""
    service: ApprovalService = request.app.state.approval_service
    return service
