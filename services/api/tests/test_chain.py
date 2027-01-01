"""Unit tests for audit ledger hash chain pure functions."""

from __future__ import annotations

import dataclasses
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.hitl.chain import GENESIS_HASH, AuditEntry, build_entry, compute_entry_hash, verify

JOB_ID = "11111111-1111-4111-8111-111111111111"
VECTOR_1_HASH = "992756be68984a2040f3370283b36106488152fef4780266a2fa4e1988a25939"
VECTOR_2_HASH = "eb86f269cb1dc5b7711e9258cead3f16cfffacca49887519977c8eddacb672ec"


def _make_chain() -> list[AuditEntry]:
    e1 = build_entry(
        job_id=JOB_ID,
        tenant_id="tenant-a",
        requester_id="requester-1",
        approver_id="approver-1",
        decision="approved",
        recorded_at=datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC),
        prev_hash=GENESIS_HASH,
    )
    e2 = build_entry(
        job_id=JOB_ID,
        tenant_id="tenant-a",
        requester_id="requester-1",
        approver_id="approver-2",
        decision="rejected",
        recorded_at=datetime(2026, 1, 1, 0, 0, 1, tzinfo=UTC),
        prev_hash=e1.entry_hash,
    )
    e3 = build_entry(
        job_id=JOB_ID,
        tenant_id="tenant-a",
        requester_id="requester-1",
        approver_id="approver-3",
        decision="approved",
        recorded_at=datetime(2026, 1, 1, 0, 0, 2, tzinfo=UTC),
        prev_hash=e2.entry_hash,
    )
    return [e1, e2, e3]


def test_compute_entry_hash_matches_golden_vectors() -> None:
    h1 = compute_entry_hash(
        job_id=JOB_ID,
        tenant_id="tenant-a",
        requester_id="requester-1",
        approver_id="approver-1",
        decision="approved",
        recorded_at=datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC),
        prev_hash="0" * 64,
    )
    assert h1 == VECTOR_1_HASH
    assert re.fullmatch(r"[0-9a-f]{64}", h1)

    h2 = compute_entry_hash(
        job_id=JOB_ID,
        tenant_id="tenant-a",
        requester_id="requester-1",
        approver_id="approver-2",
        decision="rejected",
        recorded_at=datetime(2026, 1, 1, 0, 0, 1, tzinfo=UTC),
        prev_hash=h1,
    )
    assert h2 == VECTOR_2_HASH
    assert re.fullmatch(r"[0-9a-f]{64}", h2)


def test_audit_entry_has_exact_eight_fields_without_token_or_comment() -> None:
    field_names = tuple(f.name for f in dataclasses.fields(AuditEntry))
    assert field_names == (
        "job_id",
        "tenant_id",
        "requester_id",
        "approver_id",
        "decision",
        "recorded_at",
        "prev_hash",
        "entry_hash",
    )
    assert "approval_token" not in field_names
    assert "comment" not in field_names


def test_verify_valid_three_entries() -> None:
    entries = _make_chain()
    report = verify(entries)
    assert report.valid is True
    assert report.entry_count == 3
    assert report.first_invalid_index is None


def test_verify_detects_first_tampered_decision() -> None:
    entries = _make_chain()
    tampered = [
        entries[0],
        replace(entries[1], decision="approved"),
        replace(entries[2], decision="rejected"),
    ]
    report = verify(tampered)
    assert report.valid is False
    assert report.entry_count == 3
    assert report.first_invalid_index == 1


def test_verify_detects_broken_prev_hash_chain_even_if_self_hash_recomputed() -> None:
    entries = _make_chain()
    forged_prev = "f" * 64
    forged_e2 = build_entry(
        job_id=entries[1].job_id,
        tenant_id=entries[1].tenant_id,
        requester_id=entries[1].requester_id,
        approver_id=entries[1].approver_id,
        decision=entries[1].decision,
        recorded_at=entries[1].recorded_at,
        prev_hash=forged_prev,
    )
    report = verify([entries[0], forged_e2, entries[2]])
    assert report.valid is False
    assert report.first_invalid_index == 1


def test_verify_detects_non_zero_genesis_prev_hash() -> None:
    forged_first = build_entry(
        job_id=JOB_ID,
        tenant_id="tenant-a",
        requester_id="requester-1",
        approver_id="approver-1",
        decision="approved",
        recorded_at=datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC),
        prev_hash="1" * 64,
    )
    report = verify([forged_first])
    assert report.valid is False
    assert report.entry_count == 1
    assert report.first_invalid_index == 0


def test_verify_empty_ledger_is_valid() -> None:
    report = verify([])
    assert report.valid is True
    assert report.entry_count == 0
    assert report.first_invalid_index is None


def test_recorded_at_is_normalized_to_utc_and_must_be_aware() -> None:
    def entry_at(recorded_at: datetime) -> AuditEntry:
        return build_entry(
            job_id=JOB_ID,
            tenant_id="tenant-a",
            requester_id="requester-1",
            approver_id="approver-1",
            decision="approved",
            recorded_at=recorded_at,
            prev_hash=GENESIS_HASH,
        )

    jst = datetime(2026, 1, 1, 9, 0, 0, tzinfo=timezone(timedelta(hours=9)))
    entry = entry_at(jst)
    assert entry.entry_hash == VECTOR_1_HASH
    assert entry.recorded_at.isoformat() == "2026-01-01T00:00:00+00:00"
    assert verify([replace(entry, recorded_at=jst)]).valid is True
    with pytest.raises(ValueError, match="timezone-aware"):
        entry_at(datetime(2026, 1, 1))
