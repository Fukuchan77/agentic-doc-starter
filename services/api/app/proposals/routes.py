"""FastAPI routes for document proposal analysis."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.auth.context import RequestContext, ensure_same_tenant, require_context
from app.dependencies import get_proposal_service
from app.models.contracts import AnalyzeDocumentRequest, DocumentProposal, ErrorResponse
from app.proposals.service import ProposalService  # noqa: TC001 - runtime FastAPI DI

router = APIRouter(prefix="/api/v1/proposals", tags=["proposals"])


@router.post(
    "/analyze",
    response_model=DocumentProposal,
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
    summary="Analyze extracted document payload and run deterministic gates",
)
async def analyze_document(
    payload: AnalyzeDocumentRequest,
    ctx: Annotated[RequestContext, Depends(require_context("workflow"))],
    service: Annotated[ProposalService, Depends(get_proposal_service)],
) -> DocumentProposal:
    """Produce a structured proposal gated by deterministic rules for an analyzing job."""
    ensure_same_tenant(ctx, payload.tenant_id)
    return await service.analyze(ctx, payload)
