"""Document proposal analysis service coordinating job checks, LLM calls, and tokens."""

from __future__ import annotations

import secrets
from typing import TYPE_CHECKING

from app.errors import DomainError
from app.models.jobs import ErrorCode, JobStatus
from app.proposals.composition import build_proposal

if TYPE_CHECKING:
    from app.agents.document_analyzer import DocumentAnalyzer
    from app.auth.context import RequestContext
    from app.config.settings import Settings
    from app.jobs.repository import JobRepository
    from app.models.contracts import AnalyzeDocumentRequest, DocumentProposal


class ProposalService:
    """Runs document analysis once per job, attaches a single-use approval token, and caches."""

    def __init__(
        self,
        *,
        job_repo: JobRepository,
        settings: Settings,
        analyzer: DocumentAnalyzer | None = None,
    ) -> None:
        self._jobs = job_repo
        self._settings = settings
        self._analyzer = analyzer

    def _get_analyzer(self) -> DocumentAnalyzer:
        if self._analyzer is None:
            from app.agents.document_analyzer import PydanticAiDocumentAnalyzer

            self._analyzer = PydanticAiDocumentAnalyzer(self._settings)
        return self._analyzer

    async def analyze(
        self,
        ctx: RequestContext,
        request: AnalyzeDocumentRequest,
    ) -> DocumentProposal:
        """Analyze a job's document or return its previously attached proposal."""
        record = self._jobs.get(ctx.tenant_id, request.job_id)
        if record is None:
            raise DomainError(
                code=ErrorCode.JOB_NOT_FOUND,
                status=404,
                message="Job not found.",
            )

        if (
            request.subtotal_amount != record.subtotal_amount
            or request.tax_amount != record.tax_amount
            or request.total_amount != record.total_amount
        ):
            raise DomainError(
                code=ErrorCode.VALIDATION_FAILED,
                status=422,
                message="Declared amounts do not match the registered job.",
            )

        if record.proposal is not None:
            return record.proposal

        if record.status != JobStatus.ANALYZING:
            raise DomainError(
                code=ErrorCode.JOB_NOT_READY,
                status=409,
                message="Job is not in analyzing status.",
            )

        outcome = await self._get_analyzer().assess(request.document_text, request.evidence_refs)
        proposal = build_proposal(
            request=request,
            outcome=outcome,
            settings=self._settings,
        )
        approval_token = secrets.token_urlsafe(32)
        return self._jobs.attach_proposal(
            ctx.tenant_id,
            request.job_id,
            proposal,
            approval_token,
        )
