"""Unit tests for deterministic gates, Decimal serialization, and HITL SoD."""

from __future__ import annotations

import logging
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import dev_headers


def test_analyze_blocks_arithmetic_mismatch() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/proposals/analyze",
        headers=dev_headers(roles="workflow"),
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
    approver_headers = dev_headers(actor_id="manager-b", roles="approver")

    # Self-approval must be rejected (403)
    self_approve = client.post(
        "/api/v1/approvals/decide",
        headers=dev_headers(actor_id="user-a", roles="approver"),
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
    assert self_approve.json()["code"] == "SEPARATION_OF_DUTIES_VIOLATION"

    # Distinct approver succeeds (200)
    ok = client.post(
        "/api/v1/approvals/decide",
        headers=approver_headers,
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
        headers=approver_headers,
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
    assert replay.json()["code"] == "APPROVAL_TOKEN_REPLAYED"
    assert token not in replay.text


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
    body = client.post(
        "/api/v1/proposals/analyze",
        headers=dev_headers(roles="workflow"),
        json=_analyze_payload(),
    ).json()
    assert all(check["status"] == "pass" for check in body["deterministic_checks"])
    assert body["requires_hitl"] is True


@pytest.mark.parametrize(
    "amount", [110, 110.0, "1e3", "1_000", " 110", "NaN", "\uff11\uff11\uff10"]
)
def test_analyze_rejects_amounts_that_are_not_decimal_strings(amount: object) -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/proposals/analyze",
        headers=dev_headers(roles="workflow"),
        json=_analyze_payload(total_amount=amount),
    )
    assert response.status_code == 422


def test_error_response_model_fields() -> None:
    from app.models.contracts import ErrorResponse, ValidationIssue

    simple = ErrorResponse(code="JOB_NOT_FOUND", message="Job not found.")
    assert simple.code == "JOB_NOT_FOUND"
    assert simple.message == "Job not found."
    assert simple.issues is None

    with_issues = ErrorResponse(
        code="VALIDATION_FAILED",
        message="Request validation failed.",
        issues=[ValidationIssue(loc=["body", "total_amount"], msg="Invalid", type="value_error")],
    )
    assert with_issues.issues is not None
    assert len(with_issues.issues) == 1


def test_domain_error_returns_structured_status_and_body() -> None:
    from app.errors import DomainError

    app = create_app()

    @app.get("/_test/domain-error")
    def trigger_domain_error() -> None:
        raise DomainError(code="JOB_NOT_FOUND", status=404, message="Job was not found.")

    client = TestClient(app)
    response = client.get("/_test/domain-error")
    assert response.status_code == 404
    assert response.json() == {"code": "JOB_NOT_FOUND", "message": "Job was not found."}
    assert response.headers.get("cache-control") == "no-store"


def test_validation_error_returns_issues_without_input_values() -> None:
    client = TestClient(create_app())
    secret_bad_value = "secret-bad-input-value-999"
    response = client.post(
        "/api/v1/proposals/analyze",
        headers=dev_headers(roles="workflow"),
        json=_analyze_payload(total_amount=secret_bad_value),
    )
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "VALIDATION_FAILED"
    assert isinstance(body["message"], str)
    assert isinstance(body["issues"], list)
    assert len(body["issues"]) >= 1
    first_issue = body["issues"][0]
    assert "loc" in first_issue
    assert "msg" in first_issue
    assert "input" not in first_issue
    assert secret_bad_value not in response.text
    assert response.headers.get("cache-control") == "no-store"


def test_unexpected_exception_returns_and_logs_no_internals(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app()

    @app.get("/_test/crash")
    def trigger_crash() -> None:
        msg = "sensitive db password at /internal/secret/path.py"
        raise RuntimeError(msg)

    # raise_server_exceptions stays on: nothing may reach the server, which would log it.
    client = TestClient(app)
    with caplog.at_level(logging.DEBUG):
        response = client.get("/_test/crash")
    assert "RuntimeError" in caplog.text
    assert "test_api.py" in caplog.text
    assert "sensitive db password" not in caplog.text
    assert response.status_code == 500
    assert response.json() == {
        "code": "INTERNAL_ERROR",
        "message": "Internal server error.",
    }
    assert "sensitive db password" not in response.text
    assert "/internal/secret/path.py" not in response.text
    assert "Traceback" not in response.text
    assert response.headers.get("cache-control") == "no-store"


def test_cache_control_no_store_on_200_and_404() -> None:
    client = TestClient(create_app())
    ok_res = client.get("/health")
    assert ok_res.status_code == 200
    assert ok_res.headers.get("cache-control") == "no-store"

    not_found_res = client.get("/api/v1/does-not-exist")
    assert not_found_res.status_code == 404
    assert not_found_res.headers.get("cache-control") == "no-store"
    assert not_found_res.json() == {"code": "NOT_FOUND", "message": "Not Found"}

    wrong_method = client.get("/api/v1/proposals/analyze")
    assert wrong_method.status_code == 405
    assert wrong_method.headers.get("allow") == "POST"
    assert wrong_method.json() == {"code": "METHOD_NOT_ALLOWED", "message": "Method Not Allowed"}


def test_analyze_limits_amounts_so_the_arithmetic_check_stays_exact() -> None:
    client = TestClient(create_app())

    def analyze(subtotal: str, tax: str, total: str) -> tuple[int, str | None]:
        payload = _analyze_payload(subtotal_amount=subtotal, tax_amount=tax, total_amount=total)
        response = client.post(
            "/api/v1/proposals/analyze",
            headers=dev_headers(roles="workflow"),
            json=payload,
        )
        checks = response.json().get("deterministic_checks", [])
        by_code = {check["rule_code"]: check["status"] for check in checks}
        return response.status_code, by_code.get("AMOUNT_TOTAL_MATCH")

    # Decimal rounds at 28 digits: 10**30 + 1 would compare equal to 10**30.
    assert analyze(str(10**30), "1", str(10**30)) == (422, None)
    assert analyze("1000000000000000", "0", "1000000000000000") == (422, None)
    assert analyze("1.00001", "0", "1.00001") == (422, None)

    largest = "999999999999999.9999"
    assert analyze(largest, "0", largest) == (200, "pass")
    assert analyze(largest, "-0.0001", largest) == (200, "block")
