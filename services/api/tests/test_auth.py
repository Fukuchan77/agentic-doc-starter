"""Unit and API tests for RequestContext, AccessGuard, and create_app factory."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING, Annotated
from uuid import uuid4

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from app.auth.context import RequestContext, ensure_same_tenant, require_context
from app.auth.guard import (
    AccessGuard,
    AuthenticationError,
    DevHeaderAccessGuard,
    StartupConfigurationError,
    build_access_guard,
)
from app.config.settings import Settings
from app.dependencies import get_access_guard
from app.errors import DomainError
from app.main import AppOverrides, create_app
from tests.conftest import dev_headers

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


def _analyze_payload(tenant_id: str = "tenant-local") -> dict[str, object]:
    return {
        "job_id": str(uuid4()),
        "tenant_id": tenant_id,
        "document_text": "Sample invoice.",
        "subtotal_amount": "100",
        "tax_amount": "10",
        "total_amount": "110",
        "evidence_refs": [
            {
                "page_number": 1,
                "x0": 0.1,
                "y0": 0.2,
                "x1": 0.5,
                "y1": 0.3,
                "snippet": "110",
            }
        ],
    }


def _approval_payload(
    *,
    job_id: str | None = None,
    tenant_id: str = "tenant-local",
    approval_value: str | None = None,
) -> dict[str, object]:
    return {
        "job_id": job_id or str(uuid4()),
        "tenant_id": tenant_id,
        "decision": "approved",
        "approval_token": approval_value or "tok_single_use_1234567890",
    }


@pytest.mark.parametrize(
    "missing_header",
    [None, "X-Dev-Tenant-Id", "X-Dev-Actor-Id", "X-Dev-Roles"],
)
def test_missing_dev_headers_returns_401_and_skips_business_logic(
    missing_header: str | None,
) -> None:
    app = create_app()
    called = False

    @app.get("/api/v1/_test/protected")
    def protected(
        ctx: Annotated[RequestContext, Depends(require_context("requester"))],
    ) -> dict[str, str]:
        nonlocal called
        called = True
        return {"tenant_id": ctx.tenant_id}

    headers = dev_headers(roles="requester")
    if missing_header is None:
        headers = {}
    else:
        del headers[missing_header]

    client = TestClient(app)
    response = client.get("/api/v1/_test/protected", headers=headers)
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"
    assert called is False


@pytest.mark.parametrize(
    ("header_name", "bad_value"),
    [
        ("X-Dev-Tenant-Id", "a b"),
        ("X-Dev-Tenant-Id", "a" * 129),
        ("X-Dev-Tenant-Id", ""),
        ("X-Dev-Tenant-Id", "tenant/slash"),
        ("X-Dev-Tenant-Id", "tenant-a\n"),
        ("X-Dev-Actor-Id", "a b"),
        ("X-Dev-Actor-Id", "u" * 129),
        ("X-Dev-Actor-Id", ""),
        ("X-Dev-Roles", "admin"),
        ("X-Dev-Roles", "requester,admin"),
        ("X-Dev-Roles", "requester,"),
        ("X-Dev-Roles", ""),
        ("X-Dev-Roles", "a b"),
    ],
)
def test_invalid_header_values_or_unknown_roles_return_401(
    header_name: str,
    bad_value: str,
) -> None:
    app = create_app()

    @app.get("/api/v1/_test/protected")
    def protected(
        ctx: Annotated[RequestContext, Depends(require_context("requester"))],
    ) -> dict[str, str]:
        return {"actor_id": ctx.actor_id}

    headers = dev_headers(roles="requester")
    headers[header_name] = bad_value

    client = TestClient(app)
    response = client.get("/api/v1/_test/protected", headers=headers)
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"


def test_dev_header_guard_accepts_boundary_valid_values() -> None:
    guard = DevHeaderAccessGuard()
    max_len_id = "A" * 128
    ctx = guard.authenticate(
        {
            "X-Dev-Tenant-Id": max_len_id,
            "X-Dev-Actor-Id": "user_1.name@example-org.jp",
            "X-Dev-Roles": "requester, approver",
        }
    )
    assert ctx.tenant_id == max_len_id
    assert ctx.actor_id == "user_1.name@example-org.jp"
    assert ctx.roles == frozenset({"requester", "approver"})


def test_dev_header_guard_rejects_invalid_headers_directly() -> None:
    guard = DevHeaderAccessGuard()
    with pytest.raises(AuthenticationError):
        guard.authenticate({})


def test_require_context_enforces_any_matching_role() -> None:
    app = create_app()

    @app.get("/api/v1/_test/multi-role")
    def multi_role(
        ctx: Annotated[RequestContext, Depends(require_context("approver", "workflow"))],
    ) -> dict[str, str]:
        return {"actor_id": ctx.actor_id}

    client = TestClient(app)

    # Missing all required roles -> 403 FORBIDDEN_ROLE
    forbidden = client.get("/api/v1/_test/multi-role", headers=dev_headers(roles="requester"))
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "FORBIDDEN_ROLE"

    # Having only one of the required roles succeeds (ANY semantics, not ALL)
    ok_approver = client.get("/api/v1/_test/multi-role", headers=dev_headers(roles="approver"))
    assert ok_approver.status_code == 200

    ok_workflow = client.get("/api/v1/_test/multi-role", headers=dev_headers(roles="workflow"))
    assert ok_workflow.status_code == 200


def test_ensure_same_tenant_raises_403_on_mismatch() -> None:
    ctx = RequestContext(
        tenant_id="tenant-a",
        actor_id="user-1",
        roles=frozenset({"requester"}),
    )
    ensure_same_tenant(ctx, "tenant-a")

    with pytest.raises(DomainError) as exc_info:
        ensure_same_tenant(ctx, "tenant-b")
    assert exc_info.value.status == 403
    assert exc_info.value.code == "TENANT_MISMATCH"


def test_existing_endpoints_enforce_auth_role_and_tenant() -> None:
    client = TestClient(create_app())

    # Analyze without headers -> 401
    unauth_analyze = client.post("/api/v1/proposals/analyze", json=_analyze_payload())
    assert unauth_analyze.status_code == 401
    assert unauth_analyze.json()["code"] == "UNAUTHENTICATED"

    # Analyze with wrong role -> 403 FORBIDDEN_ROLE
    wrong_role_analyze = client.post(
        "/api/v1/proposals/analyze",
        headers=dev_headers(roles="requester"),
        json=_analyze_payload(),
    )
    assert wrong_role_analyze.status_code == 403
    assert wrong_role_analyze.json()["code"] == "FORBIDDEN_ROLE"

    # Analyze with mismatched tenant -> 403 TENANT_MISMATCH
    mismatch_analyze = client.post(
        "/api/v1/proposals/analyze",
        headers=dev_headers(tenant_id="tenant-a", roles="workflow"),
        json=_analyze_payload(tenant_id="tenant-b"),
    )
    assert mismatch_analyze.status_code == 403
    assert mismatch_analyze.json()["code"] == "TENANT_MISMATCH"

    # Decide without headers -> 401
    unauth_decide = client.post("/api/v1/approvals/decide", json=_approval_payload())
    assert unauth_decide.status_code == 401
    assert unauth_decide.json()["code"] == "UNAUTHENTICATED"

    # Decide with wrong role -> 403 FORBIDDEN_ROLE
    wrong_role_decide = client.post(
        "/api/v1/approvals/decide",
        headers=dev_headers(roles="workflow"),
        json=_approval_payload(),
    )
    assert wrong_role_decide.status_code == 403
    assert wrong_role_decide.json()["code"] == "FORBIDDEN_ROLE"

    # Decide with mismatched tenant -> 403 TENANT_MISMATCH
    mismatch_decide = client.post(
        "/api/v1/approvals/decide",
        headers=dev_headers(tenant_id="tenant-a", actor_id="manager-b", roles="approver"),
        json=_approval_payload(tenant_id="tenant-b"),
    )
    assert mismatch_decide.status_code == 403
    assert mismatch_decide.json()["code"] == "TENANT_MISMATCH"


@pytest.mark.parametrize(
    ("app_env", "access_guard"),
    [
        ("local", None),
        ("staging", None),
        ("staging", "dev_headers"),
        ("production", None),
        ("production", "dev_headers"),
    ],
)
def test_startup_rejects_missing_or_dev_guard_in_non_local_env(
    app_env: str,
    access_guard: str | None,
) -> None:
    settings = Settings.model_validate({"app_env": app_env, "access_guard": access_guard})
    with pytest.raises(StartupConfigurationError):
        build_access_guard(settings)
    with pytest.raises(StartupConfigurationError):
        create_app(AppOverrides(settings=settings))


def test_build_access_guard_allows_local_dev_headers() -> None:
    settings = Settings(app_env="local", access_guard="dev_headers")
    guard = build_access_guard(settings)
    assert isinstance(guard, DevHeaderAccessGuard)


def test_custom_access_guard_protocol_override_changes_context() -> None:
    class FakeAccessGuard:
        """Fake AccessGuard implementing the Protocol without inheriting DevHeaderAccessGuard."""

        def authenticate(self, headers: Mapping[str, str]) -> RequestContext:
            _ = headers
            return RequestContext(
                tenant_id="tenant-from-fake",
                actor_id="oidc-user-42",
                roles=frozenset({"workflow"}),
            )

    fake: AccessGuard = FakeAccessGuard()
    prod_settings = Settings(app_env="production", access_guard=None)
    app = create_app(AppOverrides(settings=prod_settings, access_guard=fake))

    @app.get("/api/v1/_test/whoami")
    def whoami(
        ctx: Annotated[RequestContext, Depends(require_context("workflow"))],
    ) -> dict[str, str]:
        return {"tenant_id": ctx.tenant_id, "actor_id": ctx.actor_id}

    client = TestClient(app)
    # No X-Dev-* headers needed because the fake guard provides the context.
    response = client.get("/api/v1/_test/whoami")
    assert response.status_code == 200
    assert response.json() == {"tenant_id": "tenant-from-fake", "actor_id": "oidc-user-42"}

    # Analyze endpoint also uses the injected guard without business code changes.
    # Registering is not done for the random job_id, so 404 proves auth+tenant passed.
    analyze_res = client.post(
        "/api/v1/proposals/analyze",
        json=_analyze_payload(tenant_id="tenant-from-fake"),
    )
    assert analyze_res.status_code == 404
    assert analyze_res.json()["code"] == "JOB_NOT_FOUND"


def test_create_app_instances_have_isolated_ledger_state() -> None:
    from decimal import Decimal
    from uuid import UUID

    from app.jobs.repository import InMemoryJobRepository
    from app.models.contracts import DeterministicCheck, DocumentProposal, EvidenceBoundingBox
    from app.models.jobs import JobStatus

    job_id = str(uuid4())
    token = "tok_isolated_state_123456"

    def _make_client() -> TestClient:
        jobs = InMemoryJobRepository()
        jid = UUID(job_id)
        jobs.register(
            job_id=jid,
            tenant_id="tenant-local",
            requester_id="user-a",
            idempotency_key=f"idem-{job_id}",
            document_sha256="a" * 64,
            document_blob_uri=f"blob://documents/tenant-local/{job_id}/document.pdf",
            subtotal_amount=Decimal("100"),
            tax_amount=Decimal("10"),
            total_amount=Decimal("110"),
        )
        jobs.transition("tenant-local", jid, JobStatus.PARSING)
        jobs.transition("tenant-local", jid, JobStatus.ANALYZING)
        jobs.attach_proposal(
            "tenant-local",
            jid,
            DocumentProposal(
                job_id=jid,
                category="operating_expense",
                subtotal_amount=Decimal("100"),
                tax_amount=Decimal("10"),
                total_amount=Decimal("110"),
                summary="Summary",
                confidence=0.9,
                evidence_refs=[
                    EvidenceBoundingBox(
                        page_number=1, x0=0.1, y0=0.1, x1=0.5, y1=0.2, snippet="110"
                    )
                ],
                deterministic_checks=[
                    DeterministicCheck(rule_code="AMOUNT_TOTAL_MATCH", status="pass", message="ok")
                ],
                requires_hitl=True,
            ),
            token,
        )
        jobs.transition("tenant-local", jid, JobStatus.AWAITING_APPROVAL)
        return TestClient(create_app(AppOverrides(job_repo=jobs)))

    client_a = _make_client()
    client_b = _make_client()

    headers = dev_headers(tenant_id="tenant-local", actor_id="manager-b", roles="approver")
    payload = _approval_payload(job_id=job_id, approval_value=token)

    first_a = client_a.post("/api/v1/approvals/decide", headers=headers, json=payload)
    assert first_a.status_code == 200

    replay_a = client_a.post("/api/v1/approvals/decide", headers=headers, json=payload)
    assert replay_a.status_code == 409

    # Second app instance has its own ledger, so the same token has not been consumed there.
    first_b = client_b.post("/api/v1/approvals/decide", headers=headers, json=payload)
    assert first_b.status_code == 200


def test_importing_app_main_without_access_guard_does_not_build_app() -> None:
    env = {k: v for k, v in os.environ.items() if k not in {"ACCESS_GUARD", "APP_ENV"}}
    env["APP_ENV"] = "production"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import app.main as m; assert not hasattr(m, 'app'), 'module-level app found'",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_export_contracts_succeeds_without_access_guard(tmp_path: Path) -> None:
    env = {k: v for k, v in os.environ.items() if k not in {"ACCESS_GUARD", "APP_ENV"}}
    env["APP_ENV"] = "production"
    openapi_out = tmp_path / "openapi.json"
    sse_out = tmp_path / "sse.json"
    result = subprocess.run(  # noqa: S603 - fixed local python module invocation
        [
            sys.executable,
            "-m",
            "app.export_contracts",
            "--openapi-out",
            str(openapi_out),
            "--sse-out",
            str(sse_out),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert openapi_out.exists()
    assert sse_out.exists()


def test_get_access_guard_dependency_returns_app_state_guard() -> None:
    app = create_app()

    @app.get("/_test/guard-type")
    def guard_type(
        guard: Annotated[AccessGuard, Depends(get_access_guard)],
    ) -> dict[str, str]:
        return {"type": type(guard).__name__}

    client = TestClient(app)
    res = client.get("/_test/guard-type")
    assert res.status_code == 200
    assert res.json() == {"type": "DevHeaderAccessGuard"}


@pytest.mark.parametrize("tenant_id", [".", "..", "a..b"])
def test_dev_header_guard_rejects_dot_segments_in_tenant_id(tenant_id: str) -> None:
    headers = {"x-dev-tenant-id": tenant_id, "x-dev-actor-id": "u1", "x-dev-roles": "approver"}
    with pytest.raises(AuthenticationError):
        DevHeaderAccessGuard().authenticate(headers)


def test_malformed_json_without_credentials_is_401_not_422() -> None:
    settings = Settings(app_env="local", access_guard="dev_headers")
    client = TestClient(create_app(AppOverrides(settings=settings)))
    json_headers = {"content-type": "application/json"}

    anonymous = client.post("/api/v1/approvals/decide", content="{", headers=json_headers)
    assert anonymous.status_code == 401
    assert anonymous.json()["code"] == "UNAUTHENTICATED"
    assert anonymous.headers["cache-control"] == "no-store"

    authenticated = client.post(
        "/api/v1/approvals/decide",
        content="{",
        headers={
            **json_headers,
            "x-dev-tenant-id": "t1",
            "x-dev-actor-id": "u1",
            "x-dev-roles": "approver",
        },
    )
    assert authenticated.status_code == 422
