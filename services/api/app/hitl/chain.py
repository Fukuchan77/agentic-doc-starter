"""Pure functions for hash-chained HITL audit ledger entries and verification."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal

from app.models.jobs import IntegrityReport

if TYPE_CHECKING:
    from collections.abc import Sequence

GENESIS_HASH: str = "0" * 64


@dataclass(frozen=True, slots=True)
class AuditEntry:
    """Immutable hash-chained audit record without approval token or comment."""

    job_id: str
    tenant_id: str
    requester_id: str
    approver_id: str
    decision: Literal["approved", "rejected"]
    recorded_at: datetime
    prev_hash: str
    entry_hash: str


def _to_utc(recorded_at: datetime) -> datetime:
    """Normalize to UTC so that one instant always produces one hash."""
    if recorded_at.tzinfo is None:
        msg = "recorded_at must be timezone-aware."
        raise ValueError(msg)
    return recorded_at.astimezone(UTC)


def compute_entry_hash(
    *,
    job_id: str,
    tenant_id: str,
    requester_id: str,
    approver_id: str,
    decision: Literal["approved", "rejected"],
    recorded_at: datetime,
    prev_hash: str,
) -> str:
    """Compute the canonical SHA-256 hex digest for an audit ledger entry."""
    payload = json.dumps(
        {
            "job_id": job_id,
            "tenant_id": tenant_id,
            "requester_id": requester_id,
            "approver_id": approver_id,
            "decision": decision,
            "recorded_at": _to_utc(recorded_at).isoformat(),
            "prev_hash": prev_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_entry(
    *,
    job_id: str,
    tenant_id: str,
    requester_id: str,
    approver_id: str,
    decision: Literal["approved", "rejected"],
    recorded_at: datetime,
    prev_hash: str,
) -> AuditEntry:
    """Construct an AuditEntry with its computed hash."""
    recorded_at = _to_utc(recorded_at)
    entry_hash = compute_entry_hash(
        job_id=job_id,
        tenant_id=tenant_id,
        requester_id=requester_id,
        approver_id=approver_id,
        decision=decision,
        recorded_at=recorded_at,
        prev_hash=prev_hash,
    )
    return AuditEntry(
        job_id=job_id,
        tenant_id=tenant_id,
        requester_id=requester_id,
        approver_id=approver_id,
        decision=decision,
        recorded_at=recorded_at,
        prev_hash=prev_hash,
        entry_hash=entry_hash,
    )


def verify(entries: Sequence[AuditEntry]) -> IntegrityReport:
    """Verify hash-chain integrity across an ordered sequence of audit entries."""
    count = len(entries)
    expected_prev = GENESIS_HASH
    for idx, entry in enumerate(entries):
        if entry.prev_hash != expected_prev:
            return IntegrityReport(valid=False, entry_count=count, first_invalid_index=idx)
        recomputed = compute_entry_hash(
            job_id=entry.job_id,
            tenant_id=entry.tenant_id,
            requester_id=entry.requester_id,
            approver_id=entry.approver_id,
            decision=entry.decision,
            recorded_at=entry.recorded_at,
            prev_hash=entry.prev_hash,
        )
        if entry.entry_hash != recomputed:
            return IntegrityReport(valid=False, entry_count=count, first_invalid_index=idx)
        expected_prev = entry.entry_hash
    return IntegrityReport(valid=True, entry_count=count, first_invalid_index=None)
