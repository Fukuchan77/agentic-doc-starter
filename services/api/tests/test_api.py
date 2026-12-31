"""Unit tests for deterministic gates, Decimal serialization, and HITL SoD."""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


def test_analyze_blocks_arithmetic_mismatch() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/proposals/analyze",
        json={
            "job_id": str(uuid4()),
            "tenant_id": "tenant-local",
            "document_text": "Sample invoice for workstation purchase.",
            "subtotal_amount": "100000",
            "tax_amount": "10000",
            "total_amount": "109999",
            "evidence_refs": [
                {
                    "page_number": 1,
                    "x0": 0.1,
                    "y0": 0.2,
                    "x1": 0.5,
                    "y1": 0.3,
                    "snippet": "Total 109,999 JPY",
                }
            ],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["requires_hitl"] is True
    assert body["category"] == "manual_review"
    assert body["total_amount"] == "109999"


def test_approval_enforces_sod_and_single_use_token() -> None:
    client = TestClient(create_app())
    job_id = str(uuid4())
    token = "tok_single_use_1234567890"

    # Self-approval must be rejected (403)
    self_approve = client.post(
        "/api/v1/approvals/decide",
        json={
            "job_id": job_id,
            "tenant_id": "tenant-local",
            "requester_id": "user-a",
            "approver_id": "user-a",
            "decision": "approved",
            "approval_token": token,
        },
    )
    assert self_approve.status_code == 403

    # Distinct approver succeeds (200)
    ok = client.post(
        "/api/v1/approvals/decide",
        json={
            "job_id": job_id,
            "tenant_id": "tenant-local",
            "requester_id": "user-a",
            "approver_id": "manager-b",
            "decision": "approved",
            "approval_token": token,
        },
    )
    assert ok.status_code == 200
    assert len(ok.json()["ledger_hash"]) == 64

    # Replaying the same token must fail (409)
    replay = client.post(
        "/api/v1/approvals/decide",
        json={
            "job_id": job_id,
            "tenant_id": "tenant-local",
            "requester_id": "user-a",
            "approver_id": "manager-b",
            "decision": "approved",
            "approval_token": token,
        },
    )
    assert replay.status_code == 409


def _analyze_payload(**amounts: object) -> dict[str, object]:
    return {
        "job_id": str(uuid4()),
        "tenant_id": "tenant-local",
        "document_text": "Small stationery invoice.",
        "subtotal_amount": "100",
        "tax_amount": "10",
        "total_amount": "110",
        "evidence_refs": [
            {"page_number": 1, "x0": 0.1, "y0": 0.2, "x1": 0.5, "y1": 0.3, "snippet": "110"}
        ],
    } | amounts


def test_analyze_requires_approval_even_when_every_check_passes() -> None:
    client = TestClient(create_app())
    body = client.post("/api/v1/proposals/analyze", json=_analyze_payload()).json()
    assert all(check["status"] == "pass" for check in body["deterministic_checks"])
    assert body["requires_hitl"] is True


@pytest.mark.parametrize("amount", [110, 110.0, "1e3", "1_000", " 110", "NaN"])
def test_analyze_rejects_amounts_that_are_not_decimal_strings(amount: object) -> None:
    client = TestClient(create_app())
    response = client.post("/api/v1/proposals/analyze", json=_analyze_payload(total_amount=amount))
    assert response.status_code == 422
