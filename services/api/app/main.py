"""FastAPI entrypoint for services/api (OpenAPI 3.1 SSOT)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status

from app.config.settings import Settings, get_settings
from app.errors import register_error_handlers
from app.hitl.ledger import InMemoryAuditLedger, SeparationOfDutiesError, TokenReplayError
from app.models.contracts import (
    AnalyzeDocumentRequest,
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    DocumentProposal,
    ErrorResponse,
)
from app.rules.engine import evaluate_document_rules

_ledger = InMemoryAuditLedger()


def get_ledger() -> InMemoryAuditLedger:
    """Provide the audit ledger dependency."""
    return _ledger


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    application = FastAPI(
        title="agentic-doc-starter Agent API",
        version="0.1.0",
        description="Pydantic AI inference, deterministic validation, and HITL audit API.",
        responses={
            422: {"model": ErrorResponse},
            500: {"model": ErrorResponse},
        },
    )

    @application.middleware("http")
    async def add_no_store_header(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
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
        settings: Annotated[Settings, Depends(get_settings)],
    ) -> DocumentProposal:
        """Produce a baseline structured proposal gated by deterministic rules.

        In production/PoC, replace the baseline heuristic below with
        `build_tool_output_agent(...)` invoked asynchronously.
        """
        checks = evaluate_document_rules(
            subtotal=payload.subtotal_amount,
            tax=payload.tax_amount,
            total=payload.total_amount,
            settings=settings,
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
        ledger: Annotated[InMemoryAuditLedger, Depends(get_ledger)],
    ) -> ApprovalDecisionResponse:
        """Enforce Separation of Duties and single-use approval token consumption."""
        try:
            entry = ledger.record_decision(
                job_id=str(payload.job_id),
                tenant_id=payload.tenant_id,
                requester_id=payload.requester_id,
                approver_id=payload.approver_id,
                decision=payload.decision,
                approval_token=payload.approval_token,
            )
        except SeparationOfDutiesError as exc:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=str(exc),
            ) from exc
        except TokenReplayError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc

        return ApprovalDecisionResponse(
            job_id=payload.job_id,
            decision=entry.decision,
            ledger_hash=entry.entry_hash,
            recorded_at=entry.recorded_at,
        )

    return application


app = create_app()
