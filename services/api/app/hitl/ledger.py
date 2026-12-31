"""Tamper-evident HITL audit ledger repository and in-memory implementations.

Replace the in-memory repository with a PostgreSQL append-only implementation
when moving to Enterprise staging/production.
"""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal, Protocol

from app.hitl.chain import GENESIS_HASH, build_entry

if TYPE_CHECKING:
    from app.hitl.chain import AuditEntry


@dataclass(frozen=True, slots=True)
class LedgerDraft:
    """Input fields for appending a hash-chained entry to an audit ledger."""

    job_id: str
    tenant_id: str
    requester_id: str
    approver_id: str
    decision: Literal["approved", "rejected"]
    recorded_at: datetime | None = None


class AuditLedgerRepository(Protocol):
    """Append-only storage contract for hash-chained HITL audit entries."""

    def append(self, draft: LedgerDraft) -> AuditEntry:
        """Append a new hash-chained entry and return the stored record."""
        ...

    def entries_for_job(self, tenant_id: str, job_id: str) -> tuple[AuditEntry, ...]:
        """Return entries for a single job within the given tenant."""
        ...

    def all_entries(self) -> tuple[AuditEntry, ...]:
        """Return an immutable snapshot of all ledger entries in append order."""
        ...


class InMemoryAuditLedgerRepository:
    """Thread-safe, append-only in-memory implementation of AuditLedgerRepository."""

    def __init__(self) -> None:
        self._entries: list[AuditEntry] = []
        self._lock = threading.Lock()

    def append(self, draft: LedgerDraft) -> AuditEntry:
        """Serialize chain linkage under a lock and append a new audit entry."""
        with self._lock:
            prev_hash = self._entries[-1].entry_hash if self._entries else GENESIS_HASH
            recorded_at = (
                draft.recorded_at if draft.recorded_at is not None else datetime.now(tz=UTC)
            )
            entry = build_entry(
                job_id=draft.job_id,
                tenant_id=draft.tenant_id,
                requester_id=draft.requester_id,
                approver_id=draft.approver_id,
                decision=draft.decision,
                recorded_at=recorded_at,
                prev_hash=prev_hash,
            )
            self._entries.append(entry)
            return entry

    def entries_for_job(self, tenant_id: str, job_id: str) -> tuple[AuditEntry, ...]:
        """Return entries matching both tenant_id and job_id in append order."""
        with self._lock:
            return tuple(
                entry
                for entry in self._entries
                if entry.tenant_id == tenant_id and entry.job_id == job_id
            )

    def all_entries(self) -> tuple[AuditEntry, ...]:
        """Return an immutable tuple snapshot of all stored entries."""
        with self._lock:
            return tuple(self._entries)


class SeparationOfDutiesError(ValueError):
    """Raised when requester and approver are identical."""


class TokenReplayError(ValueError):
    """Raised when an approval token is consumed more than once."""


@dataclass(frozen=True, slots=True)
class AuditLedgerEntry:
    """Immutable hash-chained audit record."""

    job_id: str
    tenant_id: str
    requester_id: str
    approver_id: str
    decision: Literal["approved", "rejected"]
    recorded_at: datetime
    prev_hash: str
    entry_hash: str


class InMemoryAuditLedger:
    """Append-only hash-chained ledger enforcing SoD and single-use approval tokens."""

    def __init__(self) -> None:
        self._entries: list[AuditLedgerEntry] = []
        self._consumed_tokens: set[str] = set()

    @property
    def entries(self) -> tuple[AuditLedgerEntry, ...]:
        """Return immutable snapshot of ledger entries."""
        return tuple(self._entries)

    def record_decision(
        self,
        *,
        job_id: str,
        tenant_id: str,
        requester_id: str,
        approver_id: str,
        decision: Literal["approved", "rejected"],
        approval_token: str,
    ) -> AuditLedgerEntry:
        """Validate SoD + single-use token and append a hash-chained entry."""
        if requester_id == approver_id:
            msg = "Separation of Duties violation: requester cannot approve own job."
            raise SeparationOfDutiesError(msg)

        if approval_token in self._consumed_tokens:
            msg = "Approval token has already been consumed."
            raise TokenReplayError(msg)

        prev_hash = self._entries[-1].entry_hash if self._entries else "0" * 64
        recorded_at = datetime.now(tz=UTC)
        payload = json.dumps(
            {
                "job_id": job_id,
                "tenant_id": tenant_id,
                "requester_id": requester_id,
                "approver_id": approver_id,
                "decision": decision,
                "recorded_at": recorded_at.isoformat(),
                "prev_hash": prev_hash,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        entry_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()

        entry = AuditLedgerEntry(
            job_id=job_id,
            tenant_id=tenant_id,
            requester_id=requester_id,
            approver_id=approver_id,
            decision=decision,
            recorded_at=recorded_at,
            prev_hash=prev_hash,
            entry_hash=entry_hash,
        )
        self._consumed_tokens.add(approval_token)
        self._entries.append(entry)
        return entry
