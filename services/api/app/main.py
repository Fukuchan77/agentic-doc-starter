"""FastAPI application factory for services/api (OpenAPI 3.1 SSOT)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import FastAPI, Request, Response

from app.agents.document_analyzer import PydanticAiDocumentAnalyzer
from app.auth.guard import AccessGuard, build_access_guard
from app.config.settings import Settings
from app.errors import register_error_handlers, unexpected_error_response
from app.hitl.approvals import ApprovalService
from app.hitl.ledger import AuditLedgerRepository, InMemoryAuditLedgerRepository
from app.hitl.routes import router as hitl_router
from app.jobs.repository import InMemoryJobRepository, JobRepository
from app.jobs.routes import router as jobs_router
from app.models.contracts import ErrorResponse
from app.proposals.routes import router as proposals_router
from app.proposals.service import ProposalService

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.agents.document_analyzer import DocumentAnalyzer


@dataclass(frozen=True, slots=True)
class AppOverrides:
    """Optional dependency overrides for create_app()."""

    settings: Settings | None = None
    access_guard: AccessGuard | None = None
    ledger_repo: AuditLedgerRepository | None = None
    job_repo: JobRepository | None = None
    analyzer: DocumentAnalyzer | None = None


def create_app(overrides: AppOverrides | None = None) -> FastAPI:
    """Create and configure a FastAPI application with isolated per-instance state."""
    settings = (
        overrides.settings
        if overrides is not None and overrides.settings is not None
        else Settings()
    )
    access_guard = (
        overrides.access_guard
        if overrides is not None and overrides.access_guard is not None
        else build_access_guard(settings)
    )
    ledger_repo = (
        overrides.ledger_repo
        if overrides is not None and overrides.ledger_repo is not None
        else InMemoryAuditLedgerRepository()
    )
    job_repo = (
        overrides.job_repo
        if overrides is not None and overrides.job_repo is not None
        else InMemoryJobRepository()
    )
    # Built here so that a provider without credentials stops startup instead of
    # answering every analysis with 500.
    analyzer = (
        overrides.analyzer
        if overrides is not None and overrides.analyzer is not None
        else PydanticAiDocumentAnalyzer(settings)
    )
    proposal_service = ProposalService(
        job_repo=job_repo,
        settings=settings,
        analyzer=analyzer,
    )
    approval_service = ApprovalService(
        job_repo=job_repo,
        ledger_repo=ledger_repo,
    )

    application = FastAPI(
        title="agentic-doc-starter Agent API",
        version="0.1.0",
        description="Pydantic AI inference, deterministic validation, and HITL audit API.",
        responses={
            401: {"model": ErrorResponse},
            403: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            500: {"model": ErrorResponse},
        },
    )
    application.state.settings = settings
    application.state.access_guard = access_guard
    application.state.ledger_repo = ledger_repo
    application.state.job_repo = job_repo
    application.state.proposal_service = proposal_service
    application.state.approval_service = approval_service

    @application.middleware("http")
    async def add_no_store_and_catch_unexpected(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        # Caught here, not in an exception handler: Starlette re-raises after calling a
        # handler for Exception, and the server would then log the message we withhold.
        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001 - last-resort boundary
            response = unexpected_error_response(exc)
        response.headers["Cache-Control"] = "no-store"
        return response

    register_error_handlers(application)
    application.include_router(jobs_router)
    application.include_router(proposals_router)
    application.include_router(hitl_router)

    @application.get("/health")
    def health() -> dict[str, str]:
        """Liveness probe."""
        return {"status": "ok"}

    return application
