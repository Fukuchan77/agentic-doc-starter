"""Tamper-evident HITL audit ledger repository and in-memory implementation.

Replace the in-memory repository with a PostgreSQL append-only implementation
when moving to Enterprise staging/production.
"""

from __future__ import annotations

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
