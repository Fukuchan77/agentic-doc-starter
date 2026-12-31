"""FastAPI application factory for services/api (OpenAPI 3.1 SSOT)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Request, Response, status

from app.auth.context import RequestContext, ensure_same_tenant, require_context
from app.auth.guard import AccessGuard, build_access_guard
from app.config.settings import Settings
from app.dependencies import get_ledger, get_settings
from app.errors import DomainError, register_error_handlers, unexpected_error_response
from app.hitl.ledger import InMemoryAuditLedger, SeparationOfDutiesError, TokenReplayError
from app.models.contracts import (
    AnalyzeDocumentRequest,
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    DocumentProposal,
    ErrorResponse,
)
from app.models.jobs import ErrorCode
from app.rules.engine import evaluate_document_rules


@dataclass(frozen=True, slots=True)
class AppOverrides:
    """Optional dependency overrides for create_app()."""

    settings: Settings | None = None
    access_guard: AccessGuard | None = None
    ledger: InMemoryAuditLedger | None = None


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
    ledger = (
        overrides.ledger
        if overrides is not None and overrides.ledger is not None
        else InMemoryAuditLedger()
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
    application.state.ledger = ledger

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

    @application.get("/health")
    def health() -> dict[str, str]:
        """Liveness probe."""
        return {"status": "ok"}

    @application.post(
        "/api/v1/proposals/analyze",
        response_model=DocumentProposal,
        summary="Analyze extracted document payload and run deterministic gates",
    )
    def analyze_document(
        payload: AnalyzeDocumentRequest,
        ctx: Annotated[RequestContext, Depends(require_context("workflow"))],
        app_settings: Annotated[Settings, Depends(get_settings)],
    ) -> DocumentProposal:
        """Produce a baseline structured proposal gated by deterministic rules."""
        ensure_same_tenant(ctx, payload.tenant_id)
        checks = evaluate_document_rules(
            subtotal=payload.subtotal_amount,
            tax=payload.tax_amount,
            total=payload.total_amount,
            settings=app_settings,
        )
        has_block = any(c.status == "block" for c in checks)
        has_warning = any(c.status == "warning" for c in checks)

        category: Literal["capital_expense", "operating_expense", "manual_review"]
        if has_block:
            category = "manual_review"
            confidence = 0.50
        elif has_warning:
            category = "capital_expense"
            confidence = 0.88
        else:
            category = "operating_expense"
            confidence = 0.95

        return DocumentProposal(
            job_id=payload.job_id,
            category=category,
            subtotal_amount=payload.subtotal_amount,
            tax_amount=payload.tax_amount,
            total_amount=payload.total_amount,
            summary=payload.document_text[:180].strip(),
            confidence=confidence,
            evidence_refs=payload.evidence_refs,
            deterministic_checks=checks,
            # Every proposal needs a human decision: amounts are declared by the requester
            # and the model's confidence must not be able to skip approval.
            requires_hitl=True,
        )

    @application.post(
        "/api/v1/approvals/decide",
        response_model=ApprovalDecisionResponse,
        summary="Record an audited HITL decision with SoD and single-use token verification",
    )
    def decide_approval(
        payload: ApprovalDecisionRequest,
        ctx: Annotated[RequestContext, Depends(require_context("approver"))],
        app_ledger: Annotated[InMemoryAuditLedger, Depends(get_ledger)],
    ) -> ApprovalDecisionResponse:
        """Enforce Separation of Duties and single-use approval token consumption."""
        ensure_same_tenant(ctx, payload.tenant_id)
        try:
            entry = app_ledger.record_decision(
                job_id=str(payload.job_id),
                tenant_id=payload.tenant_id,
                requester_id=payload.requester_id,
                approver_id=payload.approver_id,
                decision=payload.decision,
                approval_token=payload.approval_token,
            )
        except SeparationOfDutiesError as exc:
            raise DomainError(
                code=ErrorCode.SEPARATION_OF_DUTIES_VIOLATION,
                status=status.HTTP_403_FORBIDDEN,
                message="Requester cannot approve their own job.",
            ) from exc
        except TokenReplayError as exc:
            raise DomainError(
                code=ErrorCode.APPROVAL_TOKEN_REPLAYED,
                status=status.HTTP_409_CONFLICT,
                message="Approval token was already used.",
            ) from exc

        return ApprovalDecisionResponse(
            job_id=payload.job_id,
            decision=entry.decision,
            ledger_hash=entry.entry_hash,
            recorded_at=entry.recorded_at,
        )

    return application
