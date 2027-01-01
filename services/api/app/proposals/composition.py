"""Pure proposal composition combining deterministic gates with LLM outcomes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from app.agents.document_analyzer import AnalysisFailure, AnalysisOutcome
from app.models.contracts import AnalyzeDocumentRequest, DeterministicCheck, DocumentProposal
from app.rules.engine import evaluate_document_rules

if TYPE_CHECKING:
    from app.config.settings import Settings


def build_proposal(
    *,
    request: AnalyzeDocumentRequest,
    outcome: AnalysisOutcome,
    settings: Settings,
) -> DocumentProposal:
    """Combine deterministic checks with an LLM assessment or failure into a proposal."""
    checks = list(
        evaluate_document_rules(
            subtotal=request.subtotal_amount,
            tax=request.tax_amount,
            total=request.total_amount,
            settings=settings,
        )
    )
    has_block = any(check.status == "block" for check in checks)

    category: Literal["capital_expense", "operating_expense", "manual_review"]
    if isinstance(outcome, AnalysisFailure):
        if outcome.reason == "context_budget_exceeded":
            checks.append(
                DeterministicCheck(
                    rule_code="DOCUMENT_EXCEEDS_CONTEXT",
                    status="warning",
                    message="Document exceeds local model context budget; routed to manual review.",
                )
            )
        else:
            checks.append(
                DeterministicCheck(
                    rule_code="LLM_ANALYSIS_FAILED",
                    status="warning",
                    message="LLM analysis failed; routed to manual review.",
                )
            )
        category = "manual_review"
        confidence = 0.0
        summary = request.document_text[:180].strip()
    else:
        category = "manual_review" if has_block else outcome.category
        confidence = outcome.confidence
        summary = outcome.summary[:200]

    return DocumentProposal(
        job_id=request.job_id,
        category=category,
        subtotal_amount=request.subtotal_amount,
        tax_amount=request.tax_amount,
        total_amount=request.total_amount,
        summary=summary,
        confidence=confidence,
        evidence_refs=request.evidence_refs,
        deterministic_checks=checks,
        # Every proposal requires a human decision: declared amounts are not
        # machine-verified against the source document and model confidence
        # must never bypass approval.
        requires_hitl=True,
    )
