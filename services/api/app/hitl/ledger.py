"""In-memory tamper-evident HITL audit ledger with SoD and replay protection.

Replace the backing store with PostgreSQL append-only tables when moving to
Enterprise staging/production.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal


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
