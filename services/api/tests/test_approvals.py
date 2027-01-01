"""Tests for ApprovalService decision ordering, SoD, constant-time compare, and atomicity."""

from __future__ import annotations

import hmac
import logging
import secrets
import threading
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest

from app.auth.context import RequestContext, Role
from app.errors import DomainError
from app.hitl.approvals import ApprovalService
from app.hitl.ledger import InMemoryAuditLedgerRepository, LedgerDraft
from app.jobs.repository import InMemoryJobRepository
from app.models.contracts import DeterministicCheck, DocumentProposal, EvidenceBoundingBox
from app.models.jobs import ErrorCode, JobStatus

if TYPE_CHECKING:
    from app.hitl.chain import AuditEntry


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


def _setup_job(
    job_repo: InMemoryJobRepository,
    *,
    tenant_id: str = "tenant-a",
    requester_id: str = "req-1",
    token: str | None = None,
    status: JobStatus = JobStatus.AWAITING_APPROVAL,
    requires_hitl: bool = True,
) -> tuple[UUID, str]:
    job_id = uuid4()
    tok = token or secrets.token_urlsafe(32)
    job_repo.register(
        job_id=job_id,
        tenant_id=tenant_id,
        requester_id=requester_id,
        idempotency_key=f"idem-{job_id}",
        document_sha256="a" * 64,
        document_blob_uri=f"blob://documents/{tenant_id}/{job_id}/document.pdf",
        subtotal_amount=Decimal("100000"),
        tax_amount=Decimal("10000"),
        total_amount=Decimal("110000"),
    )
    job_repo.transition(tenant_id, job_id, JobStatus.PARSING)
    job_repo.transition(tenant_id, job_id, JobStatus.ANALYZING)
    job_repo.attach_proposal(
        tenant_id,
        job_id,
        _make_proposal(job_id, requires_hitl=requires_hitl),
        tok,
    )
    if status == JobStatus.AWAITING_APPROVAL:
        job_repo.transition(tenant_id, job_id, JobStatus.AWAITING_APPROVAL)
    elif status == JobStatus.EXPIRED:
        job_repo.transition(tenant_id, job_id, JobStatus.AWAITING_APPROVAL)
        job_repo.transition(tenant_id, job_id, JobStatus.EXPIRED)
    elif status == JobStatus.FAILED:
        job_repo.transition(tenant_id, job_id, JobStatus.FAILED)
    return job_id, tok


def _ctx(
    tenant_id: str, actor_id: str, roles: frozenset[Role] = frozenset({"approver"})
) -> RequestContext:
    return RequestContext(tenant_id=tenant_id, actor_id=actor_id, roles=roles)


def test_decide_not_found_and_cross_tenant() -> None:
    jobs = InMemoryJobRepository()
    ledger = InMemoryAuditLedgerRepository()
    service = ApprovalService(job_repo=jobs, ledger_repo=ledger)
    job_id, tok = _setup_job(jobs, tenant_id="tenant-a")

    with pytest.raises(DomainError) as exc_missing:
        service.decide(
            _ctx("tenant-a", "appr-1"),
            job_id=uuid4(),
            decision="approved",
            approval_token=tok,
        )
    assert exc_missing.value.status == 404
    assert exc_missing.value.code == ErrorCode.JOB_NOT_FOUND

    with pytest.raises(DomainError) as exc_cross:
        service.decide(
            _ctx("tenant-b", "appr-1"),
            job_id=job_id,
            decision="approved",
            approval_token=tok,
        )
    assert exc_cross.value.status == 404
    assert exc_cross.value.code == ErrorCode.JOB_NOT_FOUND
    assert len(ledger.all_entries()) == 0


def test_decide_sod_violation_does_not_append_or_consume_token(
    caplog: pytest.LogCaptureFixture,
) -> None:
    jobs = InMemoryJobRepository()
    ledger = InMemoryAuditLedgerRepository()
    service = ApprovalService(job_repo=jobs, ledger_repo=ledger)
    job_id, tok = _setup_job(jobs, requester_id="user-1")

    with caplog.at_level(logging.DEBUG), pytest.raises(DomainError) as exc_info:
        service.decide(
            _ctx("tenant-a", "user-1"),
            job_id=job_id,
            decision="approved",
            approval_token=tok,
        )
    assert exc_info.value.status == 403
    assert exc_info.value.code == ErrorCode.SEPARATION_OF_DUTIES_VIOLATION
    assert tok not in exc_info.value.message
    assert tok not in caplog.text
    assert len(ledger.all_entries()) == 0

    # Valid approver can still succeed with the unconsumed token.
    outcome = service.decide(
        _ctx("tenant-a", "user-2"),
        job_id=job_id,
        decision="approved",
        approval_token=tok,
        comment="Looks good",
    )
    assert outcome.decision == "approved"
    assert len(ledger.all_entries()) == 1


def test_decide_invalid_token_and_other_job_token_do_not_consume(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    jobs = InMemoryJobRepository()
    ledger = InMemoryAuditLedgerRepository()
    service = ApprovalService(job_repo=jobs, ledger_repo=ledger)
    job_a, tok_a = _setup_job(jobs, requester_id="req-1")
    job_b, tok_b = _setup_job(jobs, requester_id="req-1")

    calls: list[tuple[str, str]] = []
    real_compare = hmac.compare_digest

    def spy_compare(a: str, b: str) -> bool:
        calls.append((a, b))
        return real_compare(a, b)

    monkeypatch.setattr(hmac, "compare_digest", spy_compare)

    with caplog.at_level(logging.DEBUG), pytest.raises(DomainError) as exc_other:
        service.decide(
            _ctx("tenant-a", "appr-1"),
            job_id=job_a,
            decision="approved",
            approval_token=tok_b,
        )
    assert exc_other.value.status == 403
    assert exc_other.value.code == ErrorCode.APPROVAL_TOKEN_INVALID
    assert tok_b not in exc_other.value.message
    assert tok_a not in exc_other.value.message
    assert tok_b not in caplog.text
    assert tok_a not in caplog.text
    assert len(calls) == 1
    assert len(ledger.all_entries()) == 0

    # Both tokens remain valid.
    out_a = service.decide(
        _ctx("tenant-a", "appr-1"),
        job_id=job_a,
        decision="approved",
        approval_token=tok_a,
    )
    out_b = service.decide(
        _ctx("tenant-a", "appr-1"),
        job_id=job_b,
        decision="rejected",
        approval_token=tok_b,
    )
    assert out_a.decision == "approved"
    assert out_b.decision == "rejected"


def test_decide_replay_vs_already_decided_and_rejected_consumes_token() -> None:
    jobs = InMemoryJobRepository()
    ledger = InMemoryAuditLedgerRepository()
    service = ApprovalService(job_repo=jobs, ledger_repo=ledger)
    job_id, tok = _setup_job(jobs, requester_id="req-1")

    outcome = service.decide(
        _ctx("tenant-a", "appr-1"),
        job_id=job_id,
        decision="rejected",
        approval_token=tok,
        comment="Private note excluded from ledger",
    )
    assert outcome.decision == "rejected"
    assert len(outcome.ledger_hash) == 64

    entries = ledger.all_entries()
    assert len(entries) == 1
    assert entries[0].decision == "rejected"
    assert entries[0].approver_id == "appr-1"
    assert entries[0].requester_id == "req-1"
    assert tok not in repr(entries[0])
    assert "Private note" not in repr(entries[0])

    # Same token -> APPROVAL_TOKEN_REPLAYED
    with pytest.raises(DomainError) as exc_replay:
        service.decide(
            _ctx("tenant-a", "appr-2"),
            job_id=job_id,
            decision="approved",
            approval_token=tok,
        )
    assert exc_replay.value.status == 409
    assert exc_replay.value.code == ErrorCode.APPROVAL_TOKEN_REPLAYED

    # Different token -> ALREADY_DECIDED
    with pytest.raises(DomainError) as exc_already:
        service.decide(
            _ctx("tenant-a", "appr-2"),
            job_id=job_id,
            decision="approved",
            approval_token=secrets.token_urlsafe(32),
        )
    assert exc_already.value.status == 409
    assert exc_already.value.code == ErrorCode.ALREADY_DECIDED


@pytest.mark.parametrize(
    "status",
    [JobStatus.ANALYZING, JobStatus.EXPIRED, JobStatus.FAILED],
)
def test_decide_rejects_non_awaiting_status(status: JobStatus) -> None:
    jobs = InMemoryJobRepository()
    ledger = InMemoryAuditLedgerRepository()
    service = ApprovalService(job_repo=jobs, ledger_repo=ledger)
    job_id, tok = _setup_job(jobs, requester_id="req-1", status=status)

    with pytest.raises(DomainError) as exc_info:
        service.decide(
            _ctx("tenant-a", "appr-1"),
            job_id=job_id,
            decision="approved",
            approval_token=tok,
        )
    assert exc_info.value.status == 409
    assert exc_info.value.code == ErrorCode.JOB_NOT_AWAITING_APPROVAL
    assert len(ledger.all_entries()) == 0


class _BlockingLedger(InMemoryAuditLedgerRepository):
    def __init__(self) -> None:
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def append(self, draft: LedgerDraft) -> AuditEntry:
        self.entered.set()
        assert self.release.wait(timeout=5.0)
        return super().append(draft)


def test_decide_serializes_concurrent_replays_and_expiry() -> None:
    jobs = InMemoryJobRepository()
    ledger = _BlockingLedger()
    service = ApprovalService(job_repo=jobs, ledger_repo=ledger)
    job_id, tok = _setup_job(jobs, requester_id="req-1")

    results: list[str] = []
    errors: list[DomainError] = []

    def run_decide(actor: str) -> None:
        try:
            service.decide(
                _ctx("tenant-a", actor),
                job_id=job_id,
                decision="approved",
                approval_token=tok,
            )
            results.append("ok")
        except DomainError as exc:
            errors.append(exc)

    def run_expire() -> None:
        try:
            jobs.transition("tenant-a", job_id, JobStatus.EXPIRED)
            results.append("expired")
        except DomainError as exc:
            errors.append(exc)

    t1 = threading.Thread(target=run_decide, args=("appr-1",))
    t1.start()
    assert ledger.entered.wait(timeout=5.0)

    t2 = threading.Thread(target=run_decide, args=("appr-2",))
    t3 = threading.Thread(target=run_expire)
    t2.start()
    t3.start()

    # Neither t2 nor t3 can finish while t1 holds the job lock inside append().
    t2.join(timeout=0.1)
    t3.join(timeout=0.1)
    assert t2.is_alive()
    assert t3.is_alive()

    ledger.release.set()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)
    t3.join(timeout=5.0)

    assert results == ["ok"]
    assert len(errors) == 2
    codes = {e.code for e in errors}
    assert codes == {ErrorCode.APPROVAL_TOKEN_REPLAYED, ErrorCode.ALREADY_DECIDED}
    assert len(ledger.all_entries()) == 1
    assert jobs.get("tenant-a", job_id) is not None
    rec = jobs.get("tenant-a", job_id)
    assert rec is not None
    assert rec.status == JobStatus.AWAITING_APPROVAL
    assert rec.decision is not None
    assert rec.decision.decision == "approved"


def test_pending_filters_tenant_and_sets_is_own_job() -> None:
    jobs = InMemoryJobRepository()
    ledger = InMemoryAuditLedgerRepository()
    service = ApprovalService(job_repo=jobs, ledger_repo=ledger)

    own_id, own_tok = _setup_job(jobs, tenant_id="tenant-a", requester_id="user-1")
    other_id, other_tok = _setup_job(jobs, tenant_id="tenant-a", requester_id="user-2")
    _setup_job(jobs, tenant_id="tenant-b", requester_id="user-3")

    items = service.pending(_ctx("tenant-a", "user-1"))
    by_id = {item.job_id: item for item in items}
    assert set(by_id) == {own_id, other_id}
    assert by_id[own_id].is_own_job is True
    assert by_id[own_id].approval_token == own_tok
    assert by_id[other_id].is_own_job is False
    assert by_id[other_id].approval_token == other_tok
    assert isinstance(by_id[own_id].awaiting_since, datetime)
    assert by_id[own_id].awaiting_since.tzinfo == UTC


@pytest.mark.parametrize("token", ["\u00e9" * 20, "\ud800" * 20])
def test_decide_rejects_a_non_ascii_token_as_invalid(token: str) -> None:
    jobs = InMemoryJobRepository()
    ledger = InMemoryAuditLedgerRepository()
    service = ApprovalService(job_repo=jobs, ledger_repo=ledger)
    job_id, _ = _setup_job(jobs)

    with pytest.raises(DomainError) as excinfo:
        service.decide(
            _ctx("tenant-a", "appr-1"), job_id=job_id, decision="approved", approval_token=token
        )

    assert excinfo.value.status == 403
    assert excinfo.value.code == ErrorCode.APPROVAL_TOKEN_INVALID
    assert ledger.all_entries() == ()
