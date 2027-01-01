"""Tests for API contract models, MoneyStr constraints, SSE union, and job enums."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError

from app.main import create_app
from app.models.contracts import (
    SSE_EVENT_ADAPTER,
    ApprovalDecisionRequest,
    DeterministicCheck,
    DocumentProposal,
    EvidenceBoundingBox,
    FailedSseEvent,
    MoneyStr,
)
from app.models.jobs import (
    CommitResponse,
    ErrorCode,
    FailureCode,
    IdempotencyKey,
    IntegrityReport,
    JobDecisionView,
    JobFailure,
    JobLedgerResponse,
    JobStatus,
    JobStatusResponse,
    LedgerEntryView,
    PendingApproval,
    RegisterJobRequest,
    RegisterJobResponse,
    StatusUpdateRequest,
)

MONEY_ADAPTER: TypeAdapter[MoneyStr] = TypeAdapter(MoneyStr)
IDEMPOTENCY_KEY_ADAPTER: TypeAdapter[IdempotencyKey] = TypeAdapter(IdempotencyKey)

EXPECTED_MONEY_PATTERN = r"^-?[0-9]{1,15}(\.[0-9]{1,4})?$"


@pytest.mark.parametrize(
    ("raw", "expected_json"),
    [
        ("128500.00", "128500.00"),
        ("0", "0"),
        ("-12.5", "-12.5"),
    ],
)
def test_money_str_accepts_plain_decimal_strings(raw: str, expected_json: str) -> None:
    parsed = MONEY_ADAPTER.validate_python(raw)
    assert isinstance(parsed, Decimal)
    assert json.loads(MONEY_ADAPTER.dump_json(parsed)) == expected_json


@pytest.mark.parametrize(
    "invalid",
    [
        128500,
        128500.0,
        True,
        None,
        [],
        "1e3",
        "1E+3",
        "1,000",
        "1_000",
        "",
        " 1",
        "1 ",
        " 1 ",
        "1.",
        ".5",
        "+1",
        "NaN",
        "Infinity",
        "128500\n",
    ],
)
def test_money_str_rejects_non_plain_decimal_inputs(invalid: object) -> None:
    with pytest.raises(ValidationError):
        MONEY_ADAPTER.validate_python(invalid)


@pytest.mark.parametrize("invalid", [128500, "1e3", "1,000", "", " 1", "1."])
def test_analyze_endpoint_returns_422_for_invalid_money_str(invalid: object) -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/proposals/analyze",
        headers={
            "X-Dev-Tenant-Id": "tenant-local",
            "X-Dev-Actor-Id": "workflow-bot",
            "X-Dev-Roles": "workflow",
        },
        json={
            "job_id": str(uuid4()),
            "tenant_id": "tenant-local",
            "document_text": "Invoice body.",
            "subtotal_amount": invalid,
            "tax_amount": "0",
            "total_amount": "0",
            "evidence_refs": [
                {
                    "page_number": 1,
                    "x0": 0.0,
                    "y0": 0.0,
                    "x1": 0.5,
                    "y1": 0.5,
                    "snippet": "0",
                }
            ],
        },
    )
    assert response.status_code == 422


def test_money_str_serializes_decimal_without_exponent_notation() -> None:
    assert json.loads(MONEY_ADAPTER.dump_json(Decimal("1E+3"))) == "1000"
    assert json.loads(MONEY_ADAPTER.dump_json(Decimal("1E-5"))) == "0.00001"


def test_money_str_rejects_non_finite_decimal() -> None:
    with pytest.raises(ValidationError):
        MONEY_ADAPTER.validate_python(Decimal("NaN"))
    with pytest.raises(ValidationError):
        MONEY_ADAPTER.validate_python(Decimal("Infinity"))


def test_openapi_schema_defines_money_fields_as_pattern_strings() -> None:
    schema = create_app().openapi()
    schemas = schema["components"]["schemas"]

    for model_name in ("AnalyzeDocumentRequest", "DocumentProposal"):
        props = schemas[model_name]["properties"]
        for field_name in ("subtotal_amount", "tax_amount", "total_amount"):
            field_schema = props[field_name]
            assert field_schema["type"] == "string", f"{model_name}.{field_name} type"
            assert field_schema.get("pattern") == EXPECTED_MONEY_PATTERN, (
                f"{model_name}.{field_name} pattern"
            )


CONFLICT_ROUTES = {
    ("post", "/api/v1/jobs"),
    ("post", "/api/v1/jobs/{job_id}/status"),
    ("post", "/api/v1/jobs/{job_id}/commit"),
    ("post", "/api/v1/proposals/analyze"),
    ("post", "/api/v1/approvals/decide"),
}
NOT_FOUND_ROUTES = {
    ("get", "/api/v1/jobs/{job_id}"),
    ("get", "/api/v1/jobs/{job_id}/ledger"),
    ("post", "/api/v1/jobs/{job_id}/dispatched"),
    ("post", "/api/v1/jobs/{job_id}/status"),
    ("post", "/api/v1/jobs/{job_id}/commit"),
    ("post", "/api/v1/proposals/analyze"),
    ("post", "/api/v1/approvals/decide"),
}


@pytest.mark.parametrize(
    ("status_code", "routes"), [("409", CONFLICT_ROUTES), ("404", NOT_FOUND_ROUTES)]
)
def test_openapi_declares_404_and_409_exactly_where_they_are_returned(
    status_code: str, routes: set[tuple[str, str]]
) -> None:
    declared = {
        (method, path): operation["responses"][status_code]["content"]["application/json"]["schema"]
        for path, operations in create_app().openapi()["paths"].items()
        for method, operation in operations.items()
        if status_code in operation["responses"]
    }
    assert set(declared) == routes
    for route, schema in declared.items():
        assert schema == {"$ref": "#/components/schemas/ErrorResponse"}, route


def test_approval_decision_request_enforces_token_and_comment_bounds() -> None:
    base = {
        "job_id": uuid4(),
        "tenant_id": "tenant-a",
        "decision": "approved",
        "approval_token": "a" * 16,
    }
    valid_no_comment = ApprovalDecisionRequest.model_validate(base)
    assert valid_no_comment.comment is None

    valid_max_comment = ApprovalDecisionRequest.model_validate(base | {"comment": "c" * 1000})
    assert valid_max_comment.comment == "c" * 1000

    with pytest.raises(ValidationError):
        ApprovalDecisionRequest.model_validate(base | {"approval_token": "a" * 15})

    with pytest.raises(ValidationError):
        ApprovalDecisionRequest.model_validate(base | {"comment": "c" * 1001})

    with pytest.raises(ValidationError):
        ApprovalDecisionRequest.model_validate(base | {"requester_id": "req-1"})

    with pytest.raises(ValidationError):
        ApprovalDecisionRequest.model_validate(base | {"approver_id": "app-1"})


def test_document_proposal_summary_enforces_max_length_200() -> None:
    base = {
        "job_id": uuid4(),
        "category": "operating_expense",
        "subtotal_amount": "100",
        "tax_amount": "10",
        "total_amount": "110",
        "summary": "s" * 200,
        "confidence": 0.9,
        "evidence_refs": [
            EvidenceBoundingBox(
                page_number=1,
                x0=0.0,
                y0=0.0,
                x1=1.0,
                y1=1.0,
                snippet="total",
            )
        ],
        "deterministic_checks": [
            DeterministicCheck(rule_code="AMOUNT_TOTAL_MATCH", status="pass", message="ok")
        ],
        "requires_hitl": True,
    }
    proposal = DocumentProposal.model_validate(base)
    assert len(proposal.summary) == 200

    with pytest.raises(ValidationError):
        DocumentProposal.model_validate(base | {"summary": "s" * 201})


def test_sse_event_union_includes_four_variants_with_failed_fields() -> None:
    schema = SSE_EVENT_ADAPTER.json_schema()
    mapping = schema["discriminator"]["mapping"]
    assert set(mapping.keys()) == {
        "step_started",
        "approval_required",
        "completed",
        "failed",
    }

    now = datetime.now(UTC)
    event = SSE_EVENT_ADAPTER.validate_python(
        {
            "type": "failed",
            "job_id": str(uuid4()),
            "code": FailureCode.DOCUMENT_PARSE_FAILED,
            "message": "Document could not be parsed.",
            "timestamp": now.isoformat(),
        }
    )
    assert isinstance(event, FailedSseEvent)
    assert event.type == "failed"
    assert event.code == "DOCUMENT_PARSE_FAILED"
    assert event.message == "Document could not be parsed."
    assert event.timestamp == now


def test_job_status_enum_values() -> None:
    assert {s.value for s in JobStatus} == {
        "queued",
        "parsing",
        "analyzing",
        "awaiting_approval",
        "completed",
        "rejected",
        "expired",
        "failed",
    }


def test_failure_code_enum_values() -> None:
    assert {c.value for c in FailureCode} == {
        "DOCUMENT_HASH_MISMATCH",
        "EVIDENCE_UNAVAILABLE",
        "DOCUMENT_TEXT_TOO_LONG",
        "DOCUMENT_PARSE_FAILED",
        "DOCUMENT_UNAVAILABLE",
        "ANALYSIS_REJECTED",
        "LEDGER_ENTRY_MISSING",
        "STEP_RETRIES_EXHAUSTED",
    }


def test_error_code_enum_values() -> None:
    assert {c.value for c in ErrorCode} == {
        "UNAUTHENTICATED",
        "FORBIDDEN_ROLE",
        "TENANT_MISMATCH",
        "JOB_NOT_FOUND",
        "VALIDATION_FAILED",
        "INVALID_STATUS_TRANSITION",
        "SEPARATION_OF_DUTIES_VIOLATION",
        "ALREADY_DECIDED",
        "APPROVAL_TOKEN_REPLAYED",
        "APPROVAL_TOKEN_INVALID",
        "JOB_NOT_AWAITING_APPROVAL",
        "JOB_NOT_READY",
        "IDEMPOTENCY_KEY_REUSED",
        "INTERNAL_ERROR",
    }
    assert len(ErrorCode) == 14


def test_job_failure_message_max_length_500() -> None:
    valid = JobFailure(code=FailureCode.DOCUMENT_PARSE_FAILED, message="m" * 500)
    assert len(valid.message) == 500

    with pytest.raises(ValidationError):
        JobFailure(code=FailureCode.DOCUMENT_PARSE_FAILED, message="m" * 501)


@pytest.mark.parametrize(
    "valid_key",
    [
        "aB0_-123",
        "k" * 8,
        "k" * 128,
        "req_2026-12-31_ABC",
    ],
)
def test_idempotency_key_accepts_valid_format(valid_key: str) -> None:
    assert IDEMPOTENCY_KEY_ADAPTER.validate_python(valid_key) == valid_key


@pytest.mark.parametrize(
    "invalid_key",
    [
        "",
        "short_7",
        "k" * 129,
        "has space1",
        "has.dot12",
        "has/slash",
        "日本語キー1234",
        "valid123\n",
    ],
)
def test_idempotency_key_rejects_invalid_format(invalid_key: str) -> None:
    with pytest.raises(ValidationError):
        IDEMPOTENCY_KEY_ADAPTER.validate_python(invalid_key)


def test_job_contract_models_validate_expected_shapes() -> None:
    job_id = uuid4()
    now = datetime.now(UTC)

    reg_req = RegisterJobRequest.model_validate(
        {
            "job_id": job_id,
            "tenant_id": "tenant-a",
            "document_sha256": "a" * 64,
            "document_blob_uri": f"blob://documents/tenant-a/{job_id}/document.pdf",
            "subtotal_amount": "100.00",
            "tax_amount": "10.00",
            "total_amount": "110.00",
        }
    )
    assert reg_req.total_amount == Decimal("110.00")

    reg_res = RegisterJobResponse(job_id=job_id, created=True, dispatched=False)
    assert reg_res.created is True

    decision_view = JobDecisionView(approver_id="app-1", decision="approved", recorded_at=now)
    status_res = JobStatusResponse(
        job_id=job_id,
        status=JobStatus.AWAITING_APPROVAL,
        requires_hitl=True,
        decision=decision_view,
        awaiting_since=now,
        created_at=now,
        updated_at=now,
    )
    assert status_res.status == JobStatus.AWAITING_APPROVAL

    update_req = StatusUpdateRequest(
        status=JobStatus.FAILED,
        failure=JobFailure(code=FailureCode.STEP_RETRIES_EXHAUSTED, message="retries exhausted"),
    )
    assert update_req.failure is not None

    proposal = DocumentProposal.model_validate(
        {
            "job_id": job_id,
            "category": "manual_review",
            "subtotal_amount": "100",
            "tax_amount": "10",
            "total_amount": "110",
            "summary": "summary",
            "confidence": 0.5,
            "evidence_refs": [
                {
                    "page_number": 1,
                    "x0": 0.0,
                    "y0": 0.0,
                    "x1": 1.0,
                    "y1": 1.0,
                    "snippet": "110",
                }
            ],
            "deterministic_checks": [],
            "requires_hitl": True,
        }
    )
    pending = PendingApproval(
        job_id=job_id,
        requester_id="req-1",
        proposal=proposal,
        approval_token="t" * 43,
        awaiting_since=now,
        is_own_job=False,
    )
    assert pending.is_own_job is False

    ledger_res = JobLedgerResponse(
        entries=[
            LedgerEntryView(
                job_id=str(job_id),
                tenant_id="tenant-a",
                requester_id="req-1",
                approver_id="app-1",
                decision="approved",
                recorded_at=now,
                prev_hash="0" * 64,
                entry_hash="1" * 64,
            )
        ],
        integrity=IntegrityReport(valid=True, entry_count=1, first_invalid_index=None),
    )
    assert ledger_res.integrity.valid is True

    commit_res = CommitResponse(job_id=job_id, committed_at=now, created=True)
    assert commit_res.created is True


def test_export_contracts_is_byte_deterministic_and_sorted(tmp_path: Path) -> None:
    from app.export_contracts import export_contracts

    first_openapi = tmp_path / "run1" / "openapi.json"
    first_sse = tmp_path / "run1" / "sse.json"
    second_openapi = tmp_path / "run2" / "openapi.json"
    second_sse = tmp_path / "run2" / "sse.json"

    export_contracts(first_openapi, first_sse)
    export_contracts(second_openapi, second_sse)

    openapi_bytes_1 = first_openapi.read_bytes()
    openapi_bytes_2 = second_openapi.read_bytes()
    sse_bytes_1 = first_sse.read_bytes()
    sse_bytes_2 = second_sse.read_bytes()

    assert openapi_bytes_1 == openapi_bytes_2
    assert sse_bytes_1 == sse_bytes_2

    openapi_text = openapi_bytes_1.decode("utf-8")
    sse_text = sse_bytes_1.decode("utf-8")

    # Single trailing newline
    assert openapi_text.endswith("\n")
    assert not openapi_text.endswith("\n\n")
    assert sse_text.endswith("\n")
    assert not sse_text.endswith("\n\n")

    openapi_obj = json.loads(openapi_text)
    sse_obj = json.loads(sse_text)

    # Exact sort_keys + indent=2 formatting
    assert (
        openapi_text == json.dumps(openapi_obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    )
    assert sse_text == json.dumps(sse_obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"

    # OpenAPI 3.1.x version
    assert openapi_obj["openapi"].startswith("3.1.")

    # SSE event type set
    assert set(sse_obj["discriminator"]["mapping"].keys()) == {
        "step_started",
        "approval_required",
        "completed",
        "failed",
    }


def test_export_contracts_is_independent_of_runtime_environment(tmp_path: Path) -> None:
    from app.export_contracts import export_contracts

    baseline_openapi = tmp_path / "base" / "openapi.json"
    baseline_sse = tmp_path / "base" / "sse.json"
    export_contracts(baseline_openapi, baseline_sse)

    sub_openapi = tmp_path / "sub" / "openapi.json"
    sub_sse = tmp_path / "sub" / "sse.json"

    env = os.environ.copy()
    env.pop("ACCESS_GUARD", None)
    env["APP_ENV"] = "production"
    env["LLM_PROFILE_FAST"] = "azure:gpt-5-mini"
    env["LLM_PROFILE_REASONING"] = "anthropic:claude-sonnet"

    service_root = Path(__file__).resolve().parent.parent
    result = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-m",
            "app.export_contracts",
            "--openapi-out",
            str(sub_openapi),
            "--sse-out",
            str(sub_sse),
        ],
        cwd=service_root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert sub_openapi.read_bytes() == baseline_openapi.read_bytes()
    assert sub_sse.read_bytes() == baseline_sse.read_bytes()
