"""Deterministic business validation gates (never delegated to LLMs)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.models.contracts import DeterministicCheck

if TYPE_CHECKING:
    from decimal import Decimal

    from app.config.settings import Settings


def evaluate_document_rules(
    *,
    subtotal: Decimal,
    tax: Decimal,
    total: Decimal,
    settings: Settings,
) -> list[DeterministicCheck]:
    """Run deterministic arithmetic and approval-threshold checks."""
    checks: list[DeterministicCheck] = []

    expected_total = subtotal + tax
    if expected_total == total:
        checks.append(
            DeterministicCheck(
                rule_code="AMOUNT_TOTAL_MATCH",
                status="pass",
                message=f"Subtotal ({subtotal}) + tax ({tax}) matches total ({total}).",
            )
        )
    else:
        checks.append(
            DeterministicCheck(
                rule_code="AMOUNT_TOTAL_MATCH",
                status="block",
                message=(
                    f"Arithmetic mismatch: subtotal ({subtotal}) + tax ({tax}) "
                    f"!= total ({total})."
                ),
            )
        )

    if total >= settings.review_amount_threshold:
        checks.append(
            DeterministicCheck(
                rule_code="APPROVAL_THRESHOLD",
                status="warning",
                message=(
                    f"Total ({total}) meets or exceeds HITL threshold "
                    f"({settings.review_amount_threshold})."
                ),
            )
        )
    else:
        checks.append(
            DeterministicCheck(
                rule_code="APPROVAL_THRESHOLD",
                status="pass",
                message="Total is below mandatory manual approval threshold.",
            )
        )

    return checks


def requires_hitl_gate(
    *,
    checks: list[DeterministicCheck],
    confidence: float,
    threshold: float,
) -> bool:
    """Return True if any deterministic rule failed/warned or confidence is below threshold."""
    if any(check.status in ("block", "warning") for check in checks):
        return True
    return confidence < threshold
