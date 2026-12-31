"""Integration-style API tests for proposals, HITL decisions, pending queue, and ledger."""

from __future__ import annotations

import asyncio
import logging
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.exceptions import UserError

from app.agents.document_analyzer import AnalysisFailure, AnalysisOutcome, LlmAssessment
from app.auth.context import RequestContext
from app.config.settings import Settings
from app.hitl import ledger as ledger_module
from app.hitl.ledger import InMemoryAuditLedgerRepository
from app.jobs.repository import InMemoryJobRepository
from app.main import AppOverrides, create_app
from app.models.contracts import AnalyzeDocumentRequest, ErrorResponse, ValidationIssue
from app.models.jobs import JobStatus
from app.proposals.service import ProposalService
from tests.conftest import dev_headers

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.models.contracts import EvidenceBoundingBox


class _SpyAnalyzer:
    def __init__(self, outcome: AnalysisOutcome | None = None) -> None:
        self.calls = 0
        self.outcome: AnalysisOutcome = outcome or LlmAssessment(
            category="operating_expense",
            summary="Reviewed invoice.",
            confidence=0.92,
        )

    async def assess(
        self,
        document_text: str,
        evidence: Sequence[EvidenceBoundingBox],
    ) -> AnalysisOutcome:
        _ = evidence
        self.calls += 1
        if len(document_text) >= 6500 and not document_text.isascii():
            return AnalysisFailure(
                reason="context_budget_exceeded",
                detail="Document exceeds local model context budget.",
            )
        return self.outcome


def _make_client(
    *,
    analyzer: _SpyAnalyzer | None = None,
    settings: Settings | None = None,
) -> tuple[TestClient, InMemoryJobRepository, InMemoryAuditLedgerRepository, _SpyAnalyzer]:
    job_repo = InMemoryJobRepository()
    ledger_repo = InMemoryAuditLedgerRepository()
    spy = analyzer or _SpyAnalyzer()
    app = create_app(
        AppOverrides(
            settings=settings or Settings(app_env="local", access_guard="dev_headers"),
            job_repo=job_repo,
            ledger_repo=ledger_repo,
            analyzer=spy,
        )
    )
    return TestClient(app), job_repo, ledger_repo, spy


def _register_and_advance(
    job_repo: InMemoryJobRepository,
    *,
    tenant_id: str = "tenant-local",
    requester_id: str = "user-a",
    subtotal: str = "100",
    tax: str = "10",
    total: str = "110",
    target_status: JobStatus = JobStatus.ANALYZING,
) -> UUID:
    job_id = uuid4()
    job_repo.register(
        job_id=job_id,
        tenant_id=tenant_id,
        requester_id=requester_id,
        idempotency_key=f"idem-{job_id}",
        document_sha256="a" * 64,
        document_blob_uri=f"blob://documents/{tenant_id}/{job_id}/document.pdf",
        subtotal_amount=Decimal(subtotal),
        tax_amount=Decimal(tax),
        total_amount=Decimal(total),
    )
    if target_status in (JobStatus.PARSING, JobStatus.ANALYZING):
        job_repo.transition(tenant_id, job_id, JobStatus.PARSING)
    if target_status == JobStatus.ANALYZING:
        job_repo.transition(tenant_id, job_id, JobStatus.ANALYZING)
    return job_id


def _analyze_payload(job_id: UUID, **overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "job_id": str(job_id),
        "tenant_id": "tenant-local",
        "document_text": "Small stationery invoice.",
        "subtotal_amount": "100",
        "tax_amount": "10",
        "total_amount": "110",
        "evidence_refs": [
            {"page_number": 1, "x0": 0.1, "y0": 0.2, "x1": 0.5, "y1": 0.3, "snippet": "110"}
        ],
    }
    return base | overrides


def test_legacy_audit_ledger_class_is_removed() -> None:
    assert not hasattr(ledger_module, "InMemoryAuditLedger")
    assert not hasattr(ledger_module, "SeparationOfDutiesError")
    assert not hasattr(ledger_module, "TokenReplayError")


def test_analyze_blocks_arithmetic_mismatch() -> None:
    client, job_repo, _, _ = _make_client()
    job_id = _register_and_advance(
        job_repo,
        subtotal="100000",
        tax="10000",
        total="109999",
    )
    response = client.post(
        "/api/v1/proposals/analyze",
        headers=dev_headers(roles="workflow"),
        json=_analyze_payload(
            job_id,
            document_text="Sample invoice for workstation purchase.",
            subtotal_amount="100000",
            tax_amount="10000",
            total_amount="109999",
        ),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["requires_hitl"] is True
    assert body["category"] == "manual_review"
    assert body["total_amount"] == "109999"
    assert "approval_token" not in response.text


def test_analyze_requires_approval_even_when_every_check_passes() -> None:
    client, job_repo, _, _ = _make_client()
    job_id = _register_and_advance(job_repo)
    response = client.post(
        "/api/v1/proposals/analyze",
        headers=dev_headers(roles="workflow"),
        json=_analyze_payload(job_id),
    )
    assert response.status_code == 200
    body = response.json()
    assert all(check["status"] == "pass" for check in body["deterministic_checks"])
    assert body["requires_hitl"] is True


def test_analyze_caches_proposal_and_generates_distinct_43_char_tokens(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client, job_repo, _, spy = _make_client()
    job_1 = _register_and_advance(job_repo, subtotal="100", tax="10", total="110")
    job_2 = _register_and_advance(job_repo, subtotal="100", tax="10", total="110")

    with caplog.at_level(logging.DEBUG):
        res1 = client.post(
            "/api/v1/proposals/analyze",
            headers=dev_headers(roles="workflow"),
            json=_analyze_payload(
                job_1,
                subtotal_amount="100.00",
                tax_amount="10.00",
                total_amount="110.00",
            ),
        )
        res2 = client.post(
            "/api/v1/proposals/analyze",
            headers=dev_headers(roles="workflow"),
            json=_analyze_payload(job_1),
        )
        res3 = client.post(
            "/api/v1/proposals/analyze",
            headers=dev_headers(roles="workflow"),
            json=_analyze_payload(job_2),
        )

    assert res1.status_code == 200
    assert res2.status_code == 200
    assert res3.status_code == 200
    assert res1.json() == res2.json()
    assert spy.calls == 2

    rec1 = job_repo.get("tenant-local", job_1)
    rec2 = job_repo.get("tenant-local", job_2)
    assert rec1 is not None
    assert rec1.approval_token is not None
    assert rec2 is not None
    assert rec2.approval_token is not None
    assert len(rec1.approval_token) == 43
    assert rec1.approval_token != rec2.approval_token
    assert rec1.approval_token not in res1.text
    assert rec1.approval_token not in caplog.text


def test_analyze_validates_job_state_tenant_amounts_and_limits() -> None:
    client, job_repo, _, spy = _make_client()
    queued_id = _register_and_advance(job_repo, target_status=JobStatus.QUEUED)
    analyzing_id = _register_and_advance(job_repo, subtotal="100", tax="10", total="110")

    # Unknown / cross-tenant -> 404
    assert (
        client.post(
            "/api/v1/proposals/analyze",
            headers=dev_headers(roles="workflow"),
            json=_analyze_payload(uuid4()),
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/proposals/analyze",
            headers=dev_headers(tenant_id="tenant-other", roles="workflow"),
            json=_analyze_payload(analyzing_id, tenant_id="tenant-other"),
        ).status_code
        == 404
    )

    # Not analyzing -> 409 JOB_NOT_READY
    res_queued = client.post(
        "/api/v1/proposals/analyze",
        headers=dev_headers(roles="workflow"),
        json=_analyze_payload(queued_id),
    )
    assert res_queued.status_code == 409
    assert res_queued.json()["code"] == "JOB_NOT_READY"

    # Declared amount mismatch -> 422
    assert (
        client.post(
            "/api/v1/proposals/analyze",
            headers=dev_headers(roles="workflow"),
            json=_analyze_payload(analyzing_id, total_amount="111"),
        ).status_code
        == 422
    )

    # Empty text, 200_001 chars, empty evidence_refs -> 422
    bad_payloads: list[dict[str, object]] = [
        {"document_text": ""},
        {"document_text": "x" * 200_001},
        {"evidence_refs": []},
    ]
    for bad in bad_payloads:
        assert (
            client.post(
                "/api/v1/proposals/analyze",
                headers=dev_headers(roles="workflow"),
                json=_analyze_payload(analyzing_id, **bad),
            ).status_code
            == 422
        )

    # Exactly 200_000 chars -> 200
    assert (
        client.post(
            "/api/v1/proposals/analyze",
            headers=dev_headers(roles="workflow"),
            json=_analyze_payload(analyzing_id, document_text="a" * 200_000),
        ).status_code
        == 200
    )
    assert spy.calls == 1


def test_analyze_local_context_budget_exceeded_skips_llm() -> None:
    from app.agents.document_analyzer import PydanticAiDocumentAnalyzer
    from tests.support.fake_models import FakeDocumentModel

    model = FakeDocumentModel()
    settings = Settings(app_env="local", access_guard="dev_headers", ollama_context_length=8192)
    analyzer = PydanticAiDocumentAnalyzer(settings, model=model.as_function_model())
    job_repo = InMemoryJobRepository()
    ledger_repo = InMemoryAuditLedgerRepository()
    app = create_app(
        AppOverrides(
            settings=settings,
            job_repo=job_repo,
            ledger_repo=ledger_repo,
            analyzer=analyzer,
        )
    )
    client = TestClient(app)
    job_id = _register_and_advance(job_repo)

    response = client.post(
        "/api/v1/proposals/analyze",
        headers=dev_headers(roles="workflow"),
        json=_analyze_payload(job_id, document_text="あ" * 7000),
    )
    assert response.status_code == 200
    body = response.json()
    assert model.call_count == 0
    assert body["category"] == "manual_review"
    assert body["requires_hitl"] is True
    assert any(
        check["rule_code"] == "DOCUMENT_EXCEEDS_CONTEXT" and check["status"] == "warning"
        for check in body["deterministic_checks"]
    )


def test_approval_routes_sod_replay_pending_ledger_and_extra_forbid() -> None:
    client, job_repo, _, _ = _make_client()
    job_id = _register_and_advance(job_repo, requester_id="user-a")

    analyze_res = client.post(
        "/api/v1/proposals/analyze",
        headers=dev_headers(roles="workflow"),
        json=_analyze_payload(job_id),
    )
    assert analyze_res.status_code == 200
    job_repo.transition("tenant-local", job_id, JobStatus.AWAITING_APPROVAL)

    # requester-only cannot list pending or decide
    assert (
        client.get(
            "/api/v1/approvals/pending",
            headers=dev_headers(actor_id="user-a", roles="requester"),
        ).status_code
        == 403
    )

    # Pending queue returns token and is_own_job
    pending_res = client.get(
        "/api/v1/approvals/pending",
        headers=dev_headers(actor_id="user-a", roles="approver"),
    )
    assert pending_res.status_code == 200
    items = pending_res.json()
    assert len(items) == 1
    assert items[0]["job_id"] == str(job_id)
    assert items[0]["is_own_job"] is True
    token = items[0]["approval_token"]
    assert len(token) == 43

    # Extra fields (requester_id / approver_id) rejected with 422
    extra_res = client.post(
        "/api/v1/approvals/decide",
        headers=dev_headers(actor_id="manager-b", roles="approver"),
        json={
            "job_id": str(job_id),
            "tenant_id": "tenant-local",
            "requester_id": "user-a",
            "approver_id": "manager-b",
            "decision": "approved",
            "approval_token": token,
        },
    )
    assert extra_res.status_code == 422

    # Self-approval must be rejected (403)
    self_approve = client.post(
        "/api/v1/approvals/decide",
        headers=dev_headers(actor_id="user-a", roles="approver"),
        json={
            "job_id": str(job_id),
            "tenant_id": "tenant-local",
            "decision": "approved",
            "approval_token": token,
        },
    )
    assert self_approve.status_code == 403
    assert self_approve.json()["code"] == "SEPARATION_OF_DUTIES_VIOLATION"
    assert token not in self_approve.text

    # requester-only cannot decide
    assert (
        client.post(
            "/api/v1/approvals/decide",
            headers=dev_headers(actor_id="manager-b", roles="requester"),
            json={
                "job_id": str(job_id),
                "tenant_id": "tenant-local",
                "decision": "approved",
                "approval_token": token,
            },
        ).status_code
        == 403
    )

    # Distinct approver succeeds (200)
    ok = client.post(
        "/api/v1/approvals/decide",
        headers=dev_headers(actor_id="manager-b", roles="approver"),
        json={
            "job_id": str(job_id),
            "tenant_id": "tenant-local",
            "decision": "approved",
            "approval_token": token,
        },
    )
    assert ok.status_code == 200
    assert len(ok.json()["ledger_hash"]) == 64

    # Replaying the same token must fail (409)
    replay = client.post(
        "/api/v1/approvals/decide",
        headers=dev_headers(actor_id="manager-b", roles="approver"),
        json={
            "job_id": str(job_id),
            "tenant_id": "tenant-local",
            "decision": "approved",
            "approval_token": token,
        },
    )
    assert replay.status_code == 409
    assert replay.json()["code"] == "APPROVAL_TOKEN_REPLAYED"
    assert token not in replay.text

    # Ledger endpoint returns entries + integrity without exposing token
    ledger_res = client.get(
        f"/api/v1/jobs/{job_id}/ledger",
        headers=dev_headers(actor_id="manager-b", roles="approver"),
    )
    assert ledger_res.status_code == 200
    assert token not in ledger_res.text
    ledger_body = ledger_res.json()
    assert ledger_body["integrity"] == {
        "valid": True,
        "entry_count": 1,
        "first_invalid_index": None,
    }
    assert len(ledger_body["entries"]) == 1
    assert set(ledger_body["entries"][0]) == {
        "job_id",
        "tenant_id",
        "requester_id",
        "approver_id",
        "decision",
        "recorded_at",
        "prev_hash",
        "entry_hash",
    }

    # Cross-tenant ledger query -> 404
    assert (
        client.get(
            f"/api/v1/jobs/{job_id}/ledger",
            headers=dev_headers(tenant_id="tenant-other", actor_id="manager-b", roles="approver"),
        ).status_code
        == 404
    )

    # GET /api/v1/jobs/{id} never exposes approval_token
    status_res = client.get(
        f"/api/v1/jobs/{job_id}",
        headers=dev_headers(actor_id="user-a", roles="requester"),
    )
    assert status_res.status_code == 200
    assert token not in status_res.text
    assert "approval_token" not in status_res.text


@pytest.mark.parametrize(
    "amount", [110, 110.0, "1e3", "1_000", " 110", "NaN", "\uff11\uff11\uff10"]
)
def test_analyze_rejects_amounts_that_are_not_decimal_strings(amount: object) -> None:
    client, job_repo, _, _ = _make_client()
    job_id = _register_and_advance(job_repo)
    response = client.post(
        "/api/v1/proposals/analyze",
        headers=dev_headers(roles="workflow"),
        json=_analyze_payload(job_id, total_amount=amount),
    )
    assert response.status_code == 422


def test_error_response_model_fields() -> None:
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
    client, job_repo, _, _ = _make_client()
    job_id = _register_and_advance(job_repo)
    secret_bad_value = "secret-bad-input-value-999"
    response = client.post(
        "/api/v1/proposals/analyze",
        headers=dev_headers(roles="workflow"),
        json=_analyze_payload(job_id, total_amount=secret_bad_value),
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
    client, job_repo, _, _ = _make_client()

    def analyze(subtotal: str, tax: str, total: str) -> tuple[int, str | None]:
        job_id = uuid4()
        job_repo.register(
            job_id=job_id,
            tenant_id="tenant-local",
            requester_id="user-a",
            idempotency_key=f"idem-{job_id}",
            document_sha256="a" * 64,
            document_blob_uri=f"blob://documents/tenant-local/{job_id}/document.pdf",
            subtotal_amount=Decimal(subtotal),
            tax_amount=Decimal(tax),
            total_amount=Decimal(total),
        )
        job_repo.transition("tenant-local", job_id, JobStatus.PARSING)
        job_repo.transition("tenant-local", job_id, JobStatus.ANALYZING)
        payload = _analyze_payload(
            job_id,
            subtotal_amount=subtotal,
            tax_amount=tax,
            total_amount=total,
        )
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


def test_status_update_can_be_repeated_after_a_lost_response() -> None:
    client, job_repo, _, _ = _make_client()
    job_id = _register_and_advance(job_repo, target_status=JobStatus.PARSING)
    headers = dev_headers(roles="workflow")

    for status in ("parsing", "analyzing", "analyzing", "awaiting_approval"):
        response = client.post(
            f"/api/v1/jobs/{job_id}/status", headers=headers, json={"status": status}
        )
        assert response.status_code == 200, response.text
    first = response.json()

    again = client.post(
        f"/api/v1/jobs/{job_id}/status", headers=headers, json={"status": "awaiting_approval"}
    )
    assert again.status_code == 200
    assert again.json() == first


async def test_concurrent_analysis_of_one_job_calls_the_model_once() -> None:
    class _SlowAnalyzer(_SpyAnalyzer):
        async def assess(
            self, document_text: str, evidence: Sequence[EvidenceBoundingBox]
        ) -> AnalysisOutcome:
            await asyncio.sleep(0.05)
            return await super().assess(document_text, evidence)

    job_repo = InMemoryJobRepository()
    analyzer = _SlowAnalyzer()
    service = ProposalService(job_repo=job_repo, settings=Settings(), analyzer=analyzer)
    job_id = _register_and_advance(job_repo)
    request = AnalyzeDocumentRequest.model_validate(_analyze_payload(job_id))
    ctx = RequestContext(tenant_id="tenant-local", actor_id="worker", roles=frozenset({"workflow"}))

    first, second = await asyncio.gather(
        service.analyze(ctx, request), service.analyze(ctx, request)
    )

    assert analyzer.calls == 1
    assert first == second


def test_cloud_profile_without_credentials_fails_at_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "OPENAI_API_VERSION"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(
        app_env="local",
        access_guard="dev_headers",
        llm_profile_fast="azure:gpt-5-mini",
        llm_profile_reasoning="azure:gpt-5-mini",
    )

    with pytest.raises(UserError):
        create_app(AppOverrides(settings=settings))
