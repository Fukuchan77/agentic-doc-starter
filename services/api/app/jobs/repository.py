"""Job repository protocol and thread-safe in-memory implementation."""

from __future__ import annotations

import re
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal, Protocol

from app.errors import DomainError
from app.jobs.state_machine import validate_transition
from app.models.jobs import ErrorCode, JobFailure, JobStatus

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from decimal import Decimal
    from uuid import UUID

    from app.models.contracts import DocumentProposal

SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
ALLOWED_BLOB_EXTS = (".pdf", ".pptx", ".xlsx")


def _default_clock() -> datetime:
    return datetime.now(tz=UTC)


def _validate_blob_uri(uri: str, tenant_id: str, job_id: UUID) -> None:
    prefix = f"blob://documents/{tenant_id}/{job_id}/document"
    valid_uris = {f"{prefix}{ext}" for ext in ALLOWED_BLOB_EXTS}
    if uri not in valid_uris:
        msg = (
            f"document_blob_uri must match 'blob://documents/{{tenant}}/{{job}}/document{{ext}}' "
            f"with ext in {ALLOWED_BLOB_EXTS}."
        )
        raise DomainError(code=ErrorCode.VALIDATION_FAILED, status=422, message=msg)


def _blob_extension(uri: str) -> str:
    return uri.rpartition(".")[2]


@dataclass(frozen=True, slots=True)
class JobDecisionRecord:
    """Recorded human decision stored on a job."""

    approver_id: str
    decision: Literal["approved", "rejected"]
    comment: str | None
    ledger_hash: str
    recorded_at: datetime


@dataclass(frozen=True, slots=True)
class JobRecord:
    """Immutable snapshot of a document review job."""

    job_id: UUID
    tenant_id: str
    requester_id: str
    idempotency_key: str
    document_sha256: str
    document_blob_uri: str
    subtotal_amount: Decimal
    tax_amount: Decimal
    total_amount: Decimal
    status: JobStatus
    dispatched: bool
    created_at: datetime
    updated_at: datetime
    awaiting_since: datetime | None = None
    failure: JobFailure | None = None
    proposal: DocumentProposal | None = None
    approval_token: str | None = field(default=None, repr=False)
    token_consumed: bool = False
    decision: JobDecisionRecord | None = None
    committed_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class RegisterResult:
    """Result of registering a job with idempotency semantics."""

    job_id: UUID
    created: bool
    dispatched: bool


@dataclass(frozen=True, slots=True)
class CommitResult:
    """Result of an idempotent job commit."""

    job_id: UUID
    committed_at: datetime
    created: bool


class LockedJobHandle(Protocol):
    """Operations permitted while holding a job's exclusive lock."""

    @property
    def record(self) -> JobRecord:
        """Current snapshot of the locked job."""
        ...

    def record_decision(
        self,
        *,
        approver_id: str,
        decision: Literal["approved", "rejected"],
        comment: str | None,
        ledger_hash: str,
        recorded_at: datetime,
    ) -> JobRecord:
        """Record a single HITL decision and mark the approval token consumed."""
        ...


class JobRepository(Protocol):
    """Storage contract for document review jobs."""

    def register(
        self,
        *,
        job_id: UUID,
        tenant_id: str,
        requester_id: str,
        idempotency_key: str,
        document_sha256: str,
        document_blob_uri: str,
        subtotal_amount: Decimal,
        tax_amount: Decimal,
        total_amount: Decimal,
    ) -> RegisterResult:
        """Register a job idempotently by (tenant_id, requester_id, idempotency_key)."""
        ...

    def get(self, tenant_id: str, job_id: UUID) -> JobRecord | None:
        """Return the job snapshot if it exists in the given tenant."""
        ...

    def mark_dispatched(self, tenant_id: str, requester_id: str, job_id: UUID) -> bool:
        """Mark a job as dispatched when owned by the given tenant and requester."""
        ...

    def attach_proposal(
        self,
        tenant_id: str,
        job_id: UUID,
        proposal: DocumentProposal,
        approval_token: str,
    ) -> DocumentProposal:
        """Attach a proposal and approval token once; return existing proposal thereafter."""
        ...

    @contextmanager
    def locked(self, tenant_id: str, job_id: UUID) -> Generator[LockedJobHandle | None]:
        """Acquire the per-job lock shared with transition() and commit()."""
        ...

    def transition(
        self,
        tenant_id: str,
        job_id: UUID,
        target: JobStatus,
        *,
        failure: JobFailure | None = None,
    ) -> JobRecord:
        """Validate and apply a status transition under the job lock."""
        ...

    def commit(self, tenant_id: str, job_id: UUID) -> CommitResult:
        """Commit an awaiting job at most once and transition it to completed."""
        ...

    def list_awaiting(self, tenant_id: str) -> tuple[JobRecord, ...]:
        """List jobs in the tenant awaiting HITL approval."""
        ...


@dataclass(slots=True)
class _MutableJobSlot:
    record: JobRecord
    lock: threading.Lock = field(default_factory=threading.Lock)


class _InMemoryLockedJobHandle:
    def __init__(self, slot: _MutableJobSlot, clock: Callable[[], datetime]) -> None:
        self._slot = slot
        self._clock = clock

    @property
    def record(self) -> JobRecord:
        """Current snapshot of the locked job."""
        return self._slot.record

    def record_decision(
        self,
        *,
        approver_id: str,
        decision: Literal["approved", "rejected"],
        comment: str | None,
        ledger_hash: str,
        recorded_at: datetime,
    ) -> JobRecord:
        """Record a single HITL decision and mark the approval token consumed."""
        current = self._slot.record
        if current.decision is not None or current.token_consumed:
            raise DomainError(
                code=ErrorCode.ALREADY_DECIDED,
                status=409,
                message="Job already has a recorded decision.",
            )
        rec_utc = (
            recorded_at.astimezone(UTC) if recorded_at.tzinfo else recorded_at.replace(tzinfo=UTC)
        )
        now = self._clock()
        decision_rec = JobDecisionRecord(
            approver_id=approver_id,
            decision=decision,
            comment=comment,
            ledger_hash=ledger_hash,
            recorded_at=rec_utc,
        )
        updated = _replace_record(
            current,
            updated_at=now,
            token_consumed=True,
            decision=decision_rec,
        )
        self._slot.record = updated
        return updated


class InMemoryJobRepository:
    """Thread-safe in-memory JobRepository sharing one lock per job across mutations."""

    def __init__(self, *, clock: Callable[[], datetime] = _default_clock) -> None:
        self._clock = clock
        self._index_lock = threading.Lock()
        self._slots: dict[tuple[str, UUID], _MutableJobSlot] = {}
        self._idempotency: dict[tuple[str, str, str], UUID] = {}

    def _get_slot(self, tenant_id: str, job_id: UUID) -> _MutableJobSlot | None:
        with self._index_lock:
            return self._slots.get((tenant_id, job_id))

    def _require_slot(self, tenant_id: str, job_id: UUID) -> _MutableJobSlot:
        slot = self._get_slot(tenant_id, job_id)
        if slot is None:
            raise DomainError(
                code=ErrorCode.JOB_NOT_FOUND,
                status=404,
                message="Job not found.",
            )
        return slot

    def register(
        self,
        *,
        job_id: UUID,
        tenant_id: str,
        requester_id: str,
        idempotency_key: str,
        document_sha256: str,
        document_blob_uri: str,
        subtotal_amount: Decimal,
        tax_amount: Decimal,
        total_amount: Decimal,
    ) -> RegisterResult:
        """Register a job idempotently by (tenant_id, requester_id, idempotency_key).

        Reusing the key of an undispatched job with different content is refused with 409.
        """
        if not SHA256_RE.match(document_sha256):
            raise DomainError(
                code=ErrorCode.VALIDATION_FAILED,
                status=422,
                message="document_sha256 must be 64 lowercase hex characters.",
            )
        _validate_blob_uri(document_blob_uri, tenant_id, job_id)

        idem_key = (tenant_id, requester_id, idempotency_key)
        with self._index_lock:
            existing_id = self._idempotency.get(idem_key)
            if existing_id is not None:
                existing = self._slots[(tenant_id, existing_id)].record
                # The caller stores and sends an undispatched job again from this request, so
                # other content would be processed under the job that was registered first.
                same_content = (
                    existing.document_sha256 == document_sha256
                    and _blob_extension(existing.document_blob_uri)
                    == _blob_extension(document_blob_uri)
                    and existing.subtotal_amount == subtotal_amount
                    and existing.tax_amount == tax_amount
                    and existing.total_amount == total_amount
                )
                if not existing.dispatched and not same_content:
                    raise DomainError(
                        code=ErrorCode.IDEMPOTENCY_KEY_REUSED,
                        status=409,
                        message="Idempotency-Key was already used with different content.",
                    )
                return RegisterResult(
                    job_id=existing_id,
                    created=False,
                    dispatched=existing.dispatched,
                )

            # job_id comes from the caller. Reusing it would replace the other job's
            # requester, amounts, decision and commit record.
            if (tenant_id, job_id) in self._slots:
                raise DomainError(
                    code=ErrorCode.VALIDATION_FAILED,
                    status=422,
                    message="job_id is already registered.",
                )

            now = self._clock()
            record = JobRecord(
                job_id=job_id,
                tenant_id=tenant_id,
                requester_id=requester_id,
                idempotency_key=idempotency_key,
                document_sha256=document_sha256,
                document_blob_uri=document_blob_uri,
                subtotal_amount=subtotal_amount,
                tax_amount=tax_amount,
                total_amount=total_amount,
                status=JobStatus.QUEUED,
                dispatched=False,
                created_at=now,
                updated_at=now,
            )
            self._slots[(tenant_id, job_id)] = _MutableJobSlot(record=record)
            self._idempotency[idem_key] = job_id
            return RegisterResult(job_id=job_id, created=True, dispatched=False)

    def get(self, tenant_id: str, job_id: UUID) -> JobRecord | None:
        """Return the job snapshot if it exists in the given tenant."""
        slot = self._get_slot(tenant_id, job_id)
        if slot is None:
            return None
        with slot.lock:
            return slot.record

    def mark_dispatched(self, tenant_id: str, requester_id: str, job_id: UUID) -> bool:
        """Mark a job as dispatched when owned by the given tenant and requester."""
        slot = self._get_slot(tenant_id, job_id)
        if slot is None:
            return False
        with slot.lock:
            current = slot.record
            if current.requester_id != requester_id:
                return False
            if current.dispatched:
                return True
            slot.record = _replace_record(current, dispatched=True, updated_at=self._clock())
            return True

    def attach_proposal(
        self,
        tenant_id: str,
        job_id: UUID,
        proposal: DocumentProposal,
        approval_token: str,
    ) -> DocumentProposal:
        """Attach a proposal and approval token once; return existing proposal thereafter."""
        slot = self._require_slot(tenant_id, job_id)
        with slot.lock:
            current = slot.record
            if current.proposal is not None:
                return current.proposal
            slot.record = _replace_record(
                current,
                proposal=proposal,
                approval_token=approval_token,
                updated_at=self._clock(),
            )
            return proposal

    @contextmanager
    def locked(self, tenant_id: str, job_id: UUID) -> Generator[LockedJobHandle | None]:
        """Acquire the per-job lock shared with transition() and commit()."""
        slot = self._get_slot(tenant_id, job_id)
        if slot is None:
            yield None
            return
        with slot.lock:
            yield _InMemoryLockedJobHandle(slot, self._clock)

    def transition(
        self,
        tenant_id: str,
        job_id: UUID,
        target: JobStatus,
        *,
        failure: JobFailure | None = None,
    ) -> JobRecord:
        """Validate and apply a status transition under the job lock."""
        slot = self._require_slot(tenant_id, job_id)
        with slot.lock:
            current = slot.record
            changed = validate_transition(current.status, target)
            if target == JobStatus.EXPIRED and current.decision is not None:
                raise DomainError(
                    code=ErrorCode.ALREADY_DECIDED,
                    status=409,
                    message="Cannot expire a job that already has a decision.",
                )
            if not changed:
                return current

            now = self._clock()
            awaiting_since = current.awaiting_since
            if target == JobStatus.AWAITING_APPROVAL and awaiting_since is None:
                awaiting_since = now.astimezone(UTC) if now.tzinfo else now.replace(tzinfo=UTC)

            new_failure = failure if target == JobStatus.FAILED else current.failure
            updated = _replace_record(
                current,
                status=target,
                awaiting_since=awaiting_since,
                failure=new_failure,
                updated_at=now,
            )
            slot.record = updated
            return updated

    def commit(self, tenant_id: str, job_id: UUID) -> CommitResult:
        """Commit an awaiting job at most once and transition it to completed."""
        slot = self._require_slot(tenant_id, job_id)
        with slot.lock:
            current = slot.record
            if current.committed_at is not None:
                return CommitResult(
                    job_id=current.job_id,
                    committed_at=current.committed_at,
                    created=False,
                )
            validate_transition(current.status, JobStatus.COMPLETED)
            now = self._clock()
            committed_at = now.astimezone(UTC) if now.tzinfo else now.replace(tzinfo=UTC)
            slot.record = _replace_record(
                current,
                status=JobStatus.COMPLETED,
                committed_at=committed_at,
                updated_at=committed_at,
            )
            return CommitResult(job_id=current.job_id, committed_at=committed_at, created=True)

    def list_awaiting(self, tenant_id: str) -> tuple[JobRecord, ...]:
        """List jobs in the tenant awaiting HITL approval."""
        with self._index_lock:
            slots = [slot for (tid, _), slot in self._slots.items() if tid == tenant_id]
        results: list[JobRecord] = []
        for slot in slots:
            with slot.lock:
                rec = slot.record
                if (
                    rec.status == JobStatus.AWAITING_APPROVAL
                    # Decided jobs keep this status until the Worker moves them on.
                    and rec.decision is None
                    and rec.proposal is not None
                    and rec.proposal.requires_hitl
                ):
                    results.append(rec)
        return tuple(results)


def _replace_record(
    current: JobRecord,
    *,
    status: JobStatus | None = None,
    dispatched: bool | None = None,
    updated_at: datetime,
    awaiting_since: datetime | None = None,
    failure: JobFailure | None = None,
    proposal: DocumentProposal | None = None,
    approval_token: str | None = None,
    token_consumed: bool | None = None,
    decision: JobDecisionRecord | None = None,
    committed_at: datetime | None = None,
) -> JobRecord:
    return JobRecord(
        job_id=current.job_id,
        tenant_id=current.tenant_id,
        requester_id=current.requester_id,
        idempotency_key=current.idempotency_key,
        document_sha256=current.document_sha256,
        document_blob_uri=current.document_blob_uri,
        subtotal_amount=current.subtotal_amount,
        tax_amount=current.tax_amount,
        total_amount=current.total_amount,
        status=current.status if status is None else status,
        dispatched=current.dispatched if dispatched is None else dispatched,
        created_at=current.created_at,
        updated_at=updated_at,
        awaiting_since=current.awaiting_since if awaiting_since is None else awaiting_since,
        failure=current.failure if failure is None else failure,
        proposal=current.proposal if proposal is None else proposal,
        approval_token=current.approval_token if approval_token is None else approval_token,
        token_consumed=current.token_consumed if token_consumed is None else token_consumed,
        decision=current.decision if decision is None else decision,
        committed_at=current.committed_at if committed_at is None else committed_at,
    )
