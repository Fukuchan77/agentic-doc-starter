"""Tests for InMemoryJobRepository idempotency, locking, decision, commit, and privacy."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.errors import DomainError
from app.jobs.repository import InMemoryJobRepository
from app.models.contracts import DeterministicCheck, DocumentProposal, EvidenceBoundingBox
from app.models.jobs import ErrorCode, FailureCode, JobFailure, JobStatus


def _make_sha(char: str = "a") -> str:
    return char * 64


def _make_uri(tenant: str, job_id: UUID, ext: str = ".pdf") -> str:
    return f"blob://documents/{tenant}/{job_id}/document{ext}"


def _make_proposal(job_id: UUID, *, requires_hitl: bool = True) -> DocumentProposal:
    return DocumentProposal(
        job_id=job_id,
        category="operating_expense",
        subtotal_amount=Decimal("100000"),
        tax_amount=Decimal("10000"),
        total_amount=Decimal("110000"),
        summary="Invoice summary",
        confidence=0.95,
        evidence_refs=[
            EvidenceBoundingBox(
                page_number=1,
                x0=0.1,
                y0=0.1,
                x1=0.5,
                y1=0.2,
                snippet="Total 110000",
            )
        ],
        deterministic_checks=[
            DeterministicCheck(
                rule_code="AMOUNT_TOTAL_MATCH",
                status="pass",
                message="Subtotal + tax equals total.",
            )
        ],
        requires_hitl=requires_hitl,
    )


def _register(
    repo: InMemoryJobRepository,
    *,
    job_id: UUID | None = None,
    tenant_id: str = "tenant-a",
    requester_id: str = "req-1",
    idempotency_key: str = "idem-key-0001",
    document_sha256: str | None = None,
    document_blob_uri: str | None = None,
) -> tuple[UUID, bool, bool]:
    jid = job_id or uuid4()
    res = repo.register(
        job_id=jid,
        tenant_id=tenant_id,
        requester_id=requester_id,
        idempotency_key=idempotency_key,
        document_sha256=document_sha256 or _make_sha(),
        document_blob_uri=document_blob_uri or _make_uri(tenant_id, jid),
        subtotal_amount=Decimal("100000"),
        tax_amount=Decimal("10000"),
        total_amount=Decimal("110000"),
    )
    return res.job_id, res.created, res.dispatched


def test_register_is_idempotent_by_tenant_requester_and_key() -> None:
    repo = InMemoryJobRepository()
    first_id, created1, dispatched1 = _register(repo, idempotency_key="key-12345678")
    assert created1 is True
    assert dispatched1 is False

    # Same tenant, requester, key -> returns first job_id, created=False
    second_id, created2, dispatched2 = _register(repo, idempotency_key="key-12345678")
    assert second_id == first_id
    assert created2 is False
    assert dispatched2 is False

    # Different requester, same tenant & key -> separate job
    other_req_id, created3, _ = _register(
        repo,
        requester_id="req-2",
        idempotency_key="key-12345678",
    )
    assert other_req_id != first_id
    assert created3 is True

    # Different tenant, same requester & key -> separate job
    other_tenant_id, created4, _ = _register(
        repo,
        tenant_id="tenant-b",
        requester_id="req-1",
        idempotency_key="key-12345678",
    )
    assert other_tenant_id != first_id
    assert created4 is True


@pytest.mark.parametrize(
    "changed",
    [
        {"document_sha256": "b" * 64},
        {"extension": ".xlsx"},
        {"subtotal_amount": "100001"},
        {"tax_amount": "10001"},
        {"total_amount": "110001"},
    ],
)
def test_undispatched_resubmission_must_match_the_registered_job(changed: dict[str, str]) -> None:
    """A reused key must not make an existing job process another document or amount."""
    client, _, _, _ = _make_app_and_repos()
    headers = {**_hdrs("tenant-a", "req-1", "requester"), "Idempotency-Key": "idem-reuse-1"}

    def submit(overrides: dict[str, str]) -> Any:
        job_id = uuid4()
        fields = {
            "document_sha256": "a" * 64,
            "subtotal_amount": "100000",
            "tax_amount": "10000",
            "total_amount": "110000",
            "extension": ".pdf",
            **overrides,
        }
        extension = fields.pop("extension")
        uri = f"blob://documents/tenant-a/{job_id}/document{extension}"
        body = {**fields, "job_id": str(job_id), "tenant_id": "tenant-a", "document_blob_uri": uri}
        return client.post("/api/v1/jobs", json=body, headers=headers)

    first = submit({})
    assert first.status_code == 201
    first_id = first.json()["job_id"]

    refused = submit(changed)
    assert refused.status_code == 409
    assert refused.json()["code"] == "IDEMPOTENCY_KEY_REUSED"

    # The same content still recovers the undispatched job.
    recovered = submit({"total_amount": "110000.00"})
    assert recovered.json() == {"job_id": first_id, "created": False, "dispatched": False}

    # Nothing is processed again after dispatch, so the first job_id is returned as is.
    client.post(f"/api/v1/jobs/{first_id}/dispatched", headers=headers)
    after = submit(changed)
    assert after.status_code == 200
    assert after.json() == {"job_id": first_id, "created": False, "dispatched": True}


def test_register_validates_sha256_and_blob_uri() -> None:
    repo = InMemoryJobRepository()
    jid = uuid4()
    with pytest.raises(DomainError) as exc_sha:
        _register(repo, job_id=jid, document_sha256="not-a-sha")
    assert exc_sha.value.code == ErrorCode.VALIDATION_FAILED
    assert exc_sha.value.status == 422

    with pytest.raises(DomainError) as exc_uri:
        _register(
            repo,
            job_id=jid,
            document_blob_uri=f"blob://documents/tenant-a/{jid}/evil.pdf",
        )
    assert exc_uri.value.code == ErrorCode.VALIDATION_FAILED
    assert exc_uri.value.status == 422

    with pytest.raises(DomainError):
        _register(
            repo,
            job_id=jid,
            document_blob_uri=f"blob://documents/tenant-a/{jid}/document.docx",
        )


def test_get_and_mark_dispatched_enforce_tenant_and_owner_isolation() -> None:
    repo = InMemoryJobRepository()
    jid, _, _ = _register(repo, tenant_id="tenant-a", requester_id="req-1")

    assert repo.get("tenant-b", jid) is None
    assert repo.get("tenant-a", jid) is not None

    assert repo.mark_dispatched("tenant-b", "req-1", jid) is False
    assert repo.mark_dispatched("tenant-a", "req-2", jid) is False
    assert repo.mark_dispatched("tenant-a", "req-1", jid) is True
    assert repo.mark_dispatched("tenant-a", "req-1", jid) is True
    rec = repo.get("tenant-a", jid)
    assert rec is not None
    assert rec.dispatched is True


def test_attach_proposal_keeps_first_proposal_and_token() -> None:
    repo = InMemoryJobRepository()
    jid, _, _ = _register(repo)
    first_proposal = _make_proposal(jid)
    second_proposal = first_proposal.model_copy(update={"summary": "Replaced summary"})

    stored1 = repo.attach_proposal("tenant-a", jid, first_proposal, "tok-first-" + "a" * 33)
    stored2 = repo.attach_proposal("tenant-a", jid, second_proposal, "tok-second-" + "b" * 32)

    assert stored1 == first_proposal
    assert stored2 == first_proposal
    rec = repo.get("tenant-a", jid)
    assert rec is not None
    assert rec.proposal == first_proposal
    assert rec.approval_token == "tok-first-" + "a" * 33


def test_token_is_excluded_from_job_record_repr() -> None:
    repo = InMemoryJobRepository()
    jid, _, _ = _register(repo)
    secret_token = "super-secret-token-value-" + "x" * 18
    repo.attach_proposal("tenant-a", jid, _make_proposal(jid), secret_token)

    rec = repo.get("tenant-a", jid)
    assert rec is not None
    assert secret_token not in repr(rec)


def test_transition_sets_awaiting_since_and_records_failure() -> None:
    base = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    now_box = [base]
    repo = InMemoryJobRepository(clock=lambda: now_box[0])
    jid, _, _ = _register(repo)

    repo.transition("tenant-a", jid, JobStatus.PARSING)
    repo.transition("tenant-a", jid, JobStatus.ANALYZING)
    awaiting = repo.transition("tenant-a", jid, JobStatus.AWAITING_APPROVAL)
    assert awaiting.awaiting_since == base

    # Transition to failed stores failure; terminal retry is idempotent
    now_box[0] = base + timedelta(minutes=5)
    failure = JobFailure(code=FailureCode.STEP_RETRIES_EXHAUSTED, message="boom")
    failed = repo.transition("tenant-a", jid, JobStatus.FAILED, failure=failure)
    assert failed.status == JobStatus.FAILED
    assert failed.failure == failure

    same = repo.transition("tenant-a", jid, JobStatus.FAILED)
    assert same.status == JobStatus.FAILED
    assert same.failure == failure


def test_expired_transition_rejects_already_decided_job() -> None:
    repo = InMemoryJobRepository()
    jid, _, _ = _register(repo)
    repo.transition("tenant-a", jid, JobStatus.PARSING)
    repo.transition("tenant-a", jid, JobStatus.ANALYZING)
    repo.transition("tenant-a", jid, JobStatus.AWAITING_APPROVAL)

    now = datetime.now(tz=UTC)
    with repo.locked("tenant-a", jid) as handle:
        assert handle is not None
        updated = handle.record_decision(
            approver_id="app-1",
            decision="approved",
            comment="Looks good",
            ledger_hash="f" * 64,
            recorded_at=now,
        )
        assert updated.token_consumed is True
        assert updated.decision is not None
        assert updated.decision.ledger_hash == "f" * 64

        with pytest.raises(DomainError) as exc_second:
            handle.record_decision(
                approver_id="app-2",
                decision="rejected",
                comment="Too late",
                ledger_hash="e" * 64,
                recorded_at=now,
            )
        assert exc_second.value.code == ErrorCode.ALREADY_DECIDED
        assert exc_second.value.status == 409

    with pytest.raises(DomainError) as exc_exp:
        repo.transition("tenant-a", jid, JobStatus.EXPIRED)
    assert exc_exp.value.code == ErrorCode.ALREADY_DECIDED
    assert exc_exp.value.status == 409


def test_locked_shares_same_lock_as_transition() -> None:
    repo = InMemoryJobRepository()
    jid, _, _ = _register(repo)
    repo.transition("tenant-a", jid, JobStatus.PARSING)

    inside_lock = threading.Event()
    release_lock = threading.Event()
    transition_finished = threading.Event()

    def hold_lock() -> None:
        with repo.locked("tenant-a", jid) as handle:
            assert handle is not None
            inside_lock.set()
            assert release_lock.wait(timeout=2.0)

    def run_transition() -> None:
        repo.transition("tenant-a", jid, JobStatus.ANALYZING)
        transition_finished.set()

    holder = threading.Thread(target=hold_lock)
    holder.start()
    assert inside_lock.wait(timeout=2.0)

    mover = threading.Thread(target=run_transition)
    mover.start()
    assert not transition_finished.wait(timeout=0.1)

    release_lock.set()
    holder.join(timeout=2.0)
    mover.join(timeout=2.0)
    assert transition_finished.is_set()


def test_locked_returns_none_for_unknown_or_other_tenant_job() -> None:
    repo = InMemoryJobRepository()
    jid, _, _ = _register(repo, tenant_id="tenant-a")
    with repo.locked("tenant-b", jid) as handle:
        assert handle is None
    with repo.locked("tenant-a", uuid4()) as handle:
        assert handle is None


def test_commit_is_at_most_once_and_serialized_under_concurrency() -> None:
    entered_clock = threading.Event()
    release_clock = threading.Event()
    second_finished = threading.Event()
    in_commit = [False]
    first_commit_call = [True]
    base = datetime(2026, 2, 1, 0, 0, tzinfo=UTC)

    def controlled_clock() -> datetime:
        if in_commit[0] and first_commit_call[0]:
            first_commit_call[0] = False
            entered_clock.set()
            release_clock.wait(timeout=2.0)
        return base

    repo = InMemoryJobRepository(clock=controlled_clock)
    jid, _, _ = _register(repo)
    repo.transition("tenant-a", jid, JobStatus.PARSING)
    repo.transition("tenant-a", jid, JobStatus.ANALYZING)
    repo.transition("tenant-a", jid, JobStatus.AWAITING_APPROVAL)

    in_commit[0] = True

    results: list[tuple[bool, datetime]] = []

    def do_commit(*, mark_second: bool) -> None:
        res = repo.commit("tenant-a", jid)
        results.append((res.created, res.committed_at))
        if mark_second:
            second_finished.set()

    t1 = threading.Thread(target=do_commit, kwargs={"mark_second": False})
    t1.start()
    assert entered_clock.wait(timeout=2.0)

    t2 = threading.Thread(target=do_commit, kwargs={"mark_second": True})
    t2.start()
    assert not second_finished.wait(timeout=0.1)

    release_clock.set()
    t1.join(timeout=2.0)
    t2.join(timeout=2.0)

    assert second_finished.is_set()
    assert len(results) == 2
    assert sum(1 for created, _ in results if created) == 1
    assert results[0][1] == results[1][1] == base

    rec = repo.get("tenant-a", jid)
    assert rec is not None
    assert rec.status == JobStatus.COMPLETED
    assert rec.committed_at == base


def test_list_awaiting_filters_by_tenant_status_and_requires_hitl() -> None:
    repo = InMemoryJobRepository()
    j_hitl, _, _ = _register(repo, tenant_id="tenant-a", idempotency_key="key-hitl-001")
    j_no_hitl, _, _ = _register(repo, tenant_id="tenant-a", idempotency_key="key-nohitl-1")
    j_queued, _, _ = _register(repo, tenant_id="tenant-a", idempotency_key="key-queued-1")
    j_other, _, _ = _register(repo, tenant_id="tenant-b", idempotency_key="key-other-01")

    for tenant, jid, hitl in (
        ("tenant-a", j_hitl, True),
        ("tenant-a", j_no_hitl, False),
        ("tenant-b", j_other, True),
    ):
        repo.transition(tenant, jid, JobStatus.PARSING)
        repo.transition(tenant, jid, JobStatus.ANALYZING)
        repo.attach_proposal(tenant, jid, _make_proposal(jid, requires_hitl=hitl), "t" * 43)
        repo.transition(tenant, jid, JobStatus.AWAITING_APPROVAL)

    assert repo.get("tenant-a", j_queued) is not None
    awaiting = repo.list_awaiting("tenant-a")
    assert [r.job_id for r in awaiting] == [j_hitl]


def test_register_refuses_a_job_id_that_is_already_registered() -> None:
    repo = InMemoryJobRepository()
    job_id = uuid4()

    def _register(requester_id: str, key: str, total: str) -> None:
        repo.register(
            job_id=job_id,
            tenant_id="t1",
            requester_id=requester_id,
            idempotency_key=key,
            document_sha256="a" * 64,
            document_blob_uri=f"blob://documents/t1/{job_id}/document.pdf",
            subtotal_amount=Decimal("100"),
            tax_amount=Decimal("10"),
            total_amount=Decimal(total),
        )

    _register("alice", "key-alice-0001", "110")
    repo.transition("t1", job_id, JobStatus.PARSING)
    before = repo.get("t1", job_id)

    for requester_id, key in (("bob", "key-bob-000001"), ("alice", "key-alice-0002")):
        with pytest.raises(DomainError) as excinfo:
            _register(requester_id, key, "999999")
        assert excinfo.value.status == 422
        assert excinfo.value.code == ErrorCode.VALIDATION_FAILED

    assert repo.get("t1", job_id) == before


def test_list_awaiting_omits_jobs_that_already_have_a_decision() -> None:
    repo = InMemoryJobRepository()
    job_id = uuid4()
    repo.register(
        job_id=job_id,
        tenant_id="t1",
        requester_id="alice",
        idempotency_key="key-alice-0001",
        document_sha256="a" * 64,
        document_blob_uri=f"blob://documents/t1/{job_id}/document.pdf",
        subtotal_amount=Decimal("100"),
        tax_amount=Decimal("10"),
        total_amount=Decimal("110"),
    )
    for status in (JobStatus.PARSING, JobStatus.ANALYZING, JobStatus.AWAITING_APPROVAL):
        repo.transition("t1", job_id, status)
    proposal = DocumentProposal.model_validate(
        {
            "job_id": job_id,
            "category": "operating_expense",
            "subtotal_amount": "100",
            "tax_amount": "10",
            "total_amount": "110",
            "summary": "summary",
            "confidence": 0.9,
            "evidence_refs": [
                {"page_number": 1, "x0": 0, "y0": 0, "x1": 1, "y1": 1, "snippet": "110"}
            ],
            "deterministic_checks": [],
            "requires_hitl": True,
        }
    )
    repo.attach_proposal("t1", job_id, proposal, "t" * 43)
    assert [job.job_id for job in repo.list_awaiting("t1")] == [job_id]

    with repo.locked("t1", job_id) as handle:
        assert handle is not None
        handle.record_decision(
            approver_id="bob",
            decision="rejected",
            comment=None,
            ledger_hash="1" * 64,
            recorded_at=datetime.now(UTC),
        )

    assert repo.list_awaiting("t1") == ()


def _make_app_and_repos():
    from fastapi.testclient import TestClient

    from app.config.settings import Settings
    from app.hitl.ledger import InMemoryAuditLedgerRepository, LedgerDraft
    from app.main import AppOverrides, create_app

    job_repo = InMemoryJobRepository()
    ledger_repo = InMemoryAuditLedgerRepository()
    app = create_app(
        AppOverrides(
            settings=Settings(app_env="local", access_guard="dev_headers"),
            job_repo=job_repo,
            ledger_repo=ledger_repo,
        )
    )
    return TestClient(app), job_repo, ledger_repo, LedgerDraft


def _hdrs(tenant: str, actor: str, roles: str) -> dict[str, str]:
    return {
        "X-Dev-Tenant-Id": tenant,
        "X-Dev-Actor-Id": actor,
        "X-Dev-Roles": roles,
    }


def test_job_routes_register_idempotency_and_validation() -> None:
    client, _, _, _ = _make_app_and_repos()
    job_id = uuid4()
    payload = {
        "job_id": str(job_id),
        "tenant_id": "tenant-a",
        "document_sha256": "a" * 64,
        "document_blob_uri": _make_uri("tenant-a", job_id),
        "subtotal_amount": "100000",
        "tax_amount": "10000",
        "total_amount": "110000",
    }

    res1 = client.post(
        "/api/v1/jobs",
        json=payload,
        headers={**_hdrs("tenant-a", "req-1", "requester"), "Idempotency-Key": "idem-0001"},
    )
    assert res1.status_code == 201
    assert res1.headers["cache-control"] == "no-store"
    assert res1.json() == {"job_id": str(job_id), "created": True, "dispatched": False}

    # Replay with same key returns 200 and original job_id
    other_id = uuid4()
    res2 = client.post(
        "/api/v1/jobs",
        json={
            **payload,
            "job_id": str(other_id),
            "document_blob_uri": _make_uri("tenant-a", other_id),
        },
        headers={**_hdrs("tenant-a", "req-1", "requester"), "Idempotency-Key": "idem-0001"},
    )
    assert res2.status_code == 200
    assert res2.json() == {"job_id": str(job_id), "created": False, "dispatched": False}

    # Invalid Idempotency-Key (7 chars) -> 422
    res_bad_key = client.post(
        "/api/v1/jobs",
        json=payload,
        headers={**_hdrs("tenant-a", "req-1", "requester"), "Idempotency-Key": "short12"},
    )
    assert res_bad_key.status_code == 422
    assert res_bad_key.json()["code"] == "VALIDATION_FAILED"

    # Tenant mismatch -> 403
    res_tenant = client.post(
        "/api/v1/jobs",
        json={**payload, "tenant_id": "tenant-b"},
        headers={**_hdrs("tenant-a", "req-1", "requester"), "Idempotency-Key": "idem-0002"},
    )
    assert res_tenant.status_code == 403
    assert res_tenant.json()["code"] == "TENANT_MISMATCH"

    # Approver-only role -> 403
    res_role = client.post(
        "/api/v1/jobs",
        json=payload,
        headers={**_hdrs("tenant-a", "appr-1", "approver"), "Idempotency-Key": "idem-0003"},
    )
    assert res_role.status_code == 403
    assert res_role.json()["code"] == "FORBIDDEN_ROLE"


def test_job_routes_dispatched_and_get_hide_tokens() -> None:
    client, job_repo, _, _ = _make_app_and_repos()
    job_id = uuid4()
    secret_token = "s" * 43
    client.post(
        "/api/v1/jobs",
        json={
            "job_id": str(job_id),
            "tenant_id": "tenant-a",
            "document_sha256": "a" * 64,
            "document_blob_uri": _make_uri("tenant-a", job_id),
            "subtotal_amount": "100000",
            "tax_amount": "10000",
            "total_amount": "110000",
        },
        headers={**_hdrs("tenant-a", "req-1", "requester"), "Idempotency-Key": "idem-disp-1"},
    )

    # Other user in same tenant -> 404
    res_other = client.post(
        f"/api/v1/jobs/{job_id}/dispatched",
        headers=_hdrs("tenant-a", "req-2", "requester"),
    )
    assert res_other.status_code == 404

    # Other tenant -> 404
    res_cross = client.post(
        f"/api/v1/jobs/{job_id}/dispatched",
        headers=_hdrs("tenant-b", "req-1", "requester"),
    )
    assert res_cross.status_code == 404

    # Owner -> 204
    res_ok = client.post(
        f"/api/v1/jobs/{job_id}/dispatched",
        headers=_hdrs("tenant-a", "req-1", "requester"),
    )
    assert res_ok.status_code == 204
    assert res_ok.headers["cache-control"] == "no-store"

    # Attach proposal and secret token, verify GET omits approval_token
    job_repo.transition("tenant-a", job_id, JobStatus.PARSING)
    job_repo.transition("tenant-a", job_id, JobStatus.ANALYZING)
    job_repo.attach_proposal("tenant-a", job_id, _make_proposal(job_id), secret_token)
    job_repo.transition("tenant-a", job_id, JobStatus.AWAITING_APPROVAL)

    res_get = client.get(
        f"/api/v1/jobs/{job_id}",
        headers=_hdrs("tenant-a", "req-1", "requester"),
    )
    assert res_get.status_code == 200
    assert res_get.headers["cache-control"] == "no-store"
    assert "approval_token" not in res_get.text
    assert secret_token not in res_get.text
    body = res_get.json()
    assert body["status"] == "awaiting_approval"
    assert body["requires_hitl"] is True
    assert body["awaiting_since"] is not None

    # Cross-tenant and unknown GET -> 404
    assert (
        client.get(
            f"/api/v1/jobs/{job_id}",
            headers=_hdrs("tenant-b", "req-1", "requester"),
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/jobs/{uuid4()}",
            headers=_hdrs("tenant-a", "req-1", "requester"),
        ).status_code
        == 404
    )


def test_job_routes_status_and_commit_enforce_ledger_and_transitions() -> None:
    client, job_repo, ledger_repo, ledger_draft_cls = _make_app_and_repos()
    job_id = uuid4()
    job_repo.register(
        job_id=job_id,
        tenant_id="tenant-a",
        requester_id="req-1",
        idempotency_key="idem-status-1",
        document_sha256="a" * 64,
        document_blob_uri=_make_uri("tenant-a", job_id),
        subtotal_amount=Decimal("100000"),
        tax_amount=Decimal("10000"),
        total_amount=Decimal("110000"),
    )
    wf = _hdrs("tenant-a", "worker-1", "workflow")

    # queued -> completed rejected (both by /status rule and state machine)
    assert (
        client.post(
            f"/api/v1/jobs/{job_id}/status", json={"status": "completed"}, headers=wf
        ).status_code
        == 409
    )

    # failed without failure details -> 422
    assert (
        client.post(
            f"/api/v1/jobs/{job_id}/status", json={"status": "failed"}, headers=wf
        ).status_code
        == 422
    )
    # failed with 501-char message -> 422
    assert (
        client.post(
            f"/api/v1/jobs/{job_id}/status",
            json={
                "status": "failed",
                "failure": {"code": "DOCUMENT_PARSE_FAILED", "message": "x" * 501},
            },
            headers=wf,
        ).status_code
        == 422
    )

    # Advance to analyzing; commit without proposal -> 409 JOB_NOT_READY
    assert (
        client.post(
            f"/api/v1/jobs/{job_id}/status", json={"status": "parsing"}, headers=wf
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/jobs/{job_id}/status", json={"status": "analyzing"}, headers=wf
        ).status_code
        == 200
    )
    res_no_prop = client.post(f"/api/v1/jobs/{job_id}/commit", headers=wf)
    assert res_no_prop.status_code == 409
    assert res_no_prop.json()["code"] == "JOB_NOT_READY"

    # Attach proposal and enter awaiting_approval
    job_repo.attach_proposal("tenant-a", job_id, _make_proposal(job_id), "t" * 43)
    res_await = client.post(
        f"/api/v1/jobs/{job_id}/status",
        json={"status": "awaiting_approval"},
        headers=wf,
    )
    assert res_await.status_code == 200
    assert res_await.json()["awaiting_since"] is not None

    # /status rejected without ledger entry -> 409
    assert (
        client.post(
            f"/api/v1/jobs/{job_id}/status", json={"status": "rejected"}, headers=wf
        ).status_code
        == 409
    )
    # /status completed even from awaiting_approval -> 409
    assert (
        client.post(
            f"/api/v1/jobs/{job_id}/status", json={"status": "completed"}, headers=wf
        ).status_code
        == 409
    )
    # commit without approved ledger entry -> 409
    assert client.post(f"/api/v1/jobs/{job_id}/commit", headers=wf).status_code == 409

    # commit with only rejected entry -> 409
    rej_job = uuid4()
    job_repo.register(
        job_id=rej_job,
        tenant_id="tenant-a",
        requester_id="req-1",
        idempotency_key="idem-rej-0001",
        document_sha256="b" * 64,
        document_blob_uri=_make_uri("tenant-a", rej_job),
        subtotal_amount=Decimal("100"),
        tax_amount=Decimal("10"),
        total_amount=Decimal("110"),
    )
    for st in (JobStatus.PARSING, JobStatus.ANALYZING):
        job_repo.transition("tenant-a", rej_job, st)
    job_repo.attach_proposal("tenant-a", rej_job, _make_proposal(rej_job), "u" * 43)
    job_repo.transition("tenant-a", rej_job, JobStatus.AWAITING_APPROVAL)
    ledger_repo.append(
        ledger_draft_cls(
            job_id=str(rej_job),
            tenant_id="tenant-a",
            requester_id="req-1",
            approver_id="appr-1",
            decision="rejected",
        )
    )
    assert client.post(f"/api/v1/jobs/{rej_job}/commit", headers=wf).status_code == 409
    assert (
        client.post(
            f"/api/v1/jobs/{rej_job}/status", json={"status": "rejected"}, headers=wf
        ).status_code
        == 200
    )

    # Approve job_id in ledger -> commit succeeds (created=True), then idempotent (created=False)
    ledger_repo.append(
        ledger_draft_cls(
            job_id=str(job_id),
            tenant_id="tenant-a",
            requester_id="req-1",
            approver_id="appr-1",
            decision="approved",
        )
    )
    res_commit1 = client.post(f"/api/v1/jobs/{job_id}/commit", headers=wf)
    assert res_commit1.status_code == 200
    assert res_commit1.headers["cache-control"] == "no-store"
    assert res_commit1.json()["created"] is True

    res_get = client.get(f"/api/v1/jobs/{job_id}", headers=wf)
    assert res_get.json()["status"] == "completed"

    res_commit2 = client.post(f"/api/v1/jobs/{job_id}/commit", headers=wf)
    assert res_commit2.status_code == 200
    assert res_commit2.json()["created"] is False

    # Missing job on commit -> 404
    assert client.post(f"/api/v1/jobs/{uuid4()}/commit", headers=wf).status_code == 404
