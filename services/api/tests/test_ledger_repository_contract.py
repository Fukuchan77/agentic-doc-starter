"""Parameterized contract tests for AuditLedgerRepository implementations."""

from __future__ import annotations

import dataclasses
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from app.hitl import chain
from app.hitl.chain import GENESIS_HASH, AuditEntry, compute_entry_hash, verify
from app.hitl.ledger import (
    AuditLedgerRepository,
    InMemoryAuditLedgerRepository,
    LedgerDraft,
)

RepoFactory = Callable[[], AuditLedgerRepository]

REPO_FACTORIES = [
    pytest.param(InMemoryAuditLedgerRepository, id="in_memory"),
]

BASE_TIME = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)


def _make_draft(
    *,
    job_id: str = "11111111-1111-4111-8111-111111111111",
    tenant_id: str = "tenant-a",
    requester_id: str = "requester-1",
    approver_id: str = "approver-1",
    decision: str = "approved",
    recorded_at: datetime | None = BASE_TIME,
) -> LedgerDraft:
    assert decision in ("approved", "rejected")
    return LedgerDraft(
        job_id=job_id,
        tenant_id=tenant_id,
        requester_id=requester_id,
        approver_id=approver_id,
        decision=decision,
        recorded_at=recorded_at,
    )


def test_protocol_exposes_only_append_and_read_methods() -> None:
    public_methods = {
        name
        for name, value in vars(AuditLedgerRepository).items()
        if not name.startswith("_") and callable(value)
    }
    assert public_methods == {"append", "entries_for_job", "all_entries"}


def test_ledger_draft_excludes_token_and_comment() -> None:
    field_names = {f.name for f in dataclasses.fields(LedgerDraft)}
    assert "approval_token" not in field_names
    assert "comment" not in field_names


@pytest.mark.parametrize("repo_factory", REPO_FACTORIES)
def test_implementation_has_no_mutation_or_delete_methods(repo_factory: RepoFactory) -> None:
    repo = repo_factory()
    forbidden = ("update", "delete", "remove", "clear", "pop", "reorder", "sort", "replace")
    for name in forbidden:
        assert not hasattr(repo, name)


@pytest.mark.parametrize("repo_factory", REPO_FACTORIES)
def test_append_chains_prev_hash_and_matches_compute_entry_hash(
    repo_factory: RepoFactory,
) -> None:
    repo = repo_factory()
    e1 = repo.append(_make_draft(approver_id="approver-1", recorded_at=BASE_TIME))
    e2 = repo.append(
        _make_draft(
            approver_id="approver-2",
            decision="rejected",
            recorded_at=BASE_TIME + timedelta(seconds=1),
        )
    )

    assert isinstance(e1, AuditEntry)
    assert e1.prev_hash == GENESIS_HASH
    assert e1.entry_hash == compute_entry_hash(
        job_id=e1.job_id,
        tenant_id=e1.tenant_id,
        requester_id=e1.requester_id,
        approver_id=e1.approver_id,
        decision=e1.decision,
        recorded_at=e1.recorded_at,
        prev_hash=GENESIS_HASH,
    )

    assert e2.prev_hash == e1.entry_hash
    assert e2.entry_hash == compute_entry_hash(
        job_id=e2.job_id,
        tenant_id=e2.tenant_id,
        requester_id=e2.requester_id,
        approver_id=e2.approver_id,
        decision=e2.decision,
        recorded_at=e2.recorded_at,
        prev_hash=e1.entry_hash,
    )

    report = verify(repo.all_entries())
    assert report.valid is True
    assert report.entry_count == 2
    assert report.first_invalid_index is None


@pytest.mark.parametrize("repo_factory", REPO_FACTORIES)
def test_append_defaults_recorded_at_to_utc_when_omitted(repo_factory: RepoFactory) -> None:
    repo = repo_factory()
    entry = repo.append(_make_draft(recorded_at=None))
    assert entry.recorded_at.tzinfo is UTC
    assert verify(repo.all_entries()).valid is True


@pytest.mark.parametrize("repo_factory", REPO_FACTORIES)
def test_entries_for_job_isolates_tenants(repo_factory: RepoFactory) -> None:
    repo = repo_factory()
    shared_job_id = "22222222-2222-4222-8222-222222222222"
    entry_a = repo.append(_make_draft(job_id=shared_job_id, tenant_id="tenant-a"))
    repo.append(
        _make_draft(
            job_id="33333333-3333-4333-8333-333333333333",
            tenant_id="tenant-a",
        )
    )

    assert repo.entries_for_job("tenant-a", shared_job_id) == (entry_a,)
    assert repo.entries_for_job("tenant-b", shared_job_id) == ()
    assert isinstance(repo.entries_for_job("tenant-a", shared_job_id), tuple)


@pytest.mark.parametrize("repo_factory", REPO_FACTORIES)
def test_all_entries_returns_immutable_tuple_snapshot(repo_factory: RepoFactory) -> None:
    repo = repo_factory()
    e1 = repo.append(_make_draft(approver_id="approver-1"))
    snapshot = repo.all_entries()

    assert isinstance(snapshot, tuple)
    assert snapshot == (e1,)

    e2 = repo.append(_make_draft(approver_id="approver-2"))
    assert snapshot == (e1,)
    assert repo.all_entries() == (e1, e2)


@pytest.mark.parametrize("repo_factory", REPO_FACTORIES)
def test_repository_does_not_enforce_sod_or_tokens(repo_factory: RepoFactory) -> None:
    repo = repo_factory()
    entry = repo.append(
        _make_draft(
            requester_id="same-actor",
            approver_id="same-actor",
            decision="approved",
        )
    )
    assert entry.requester_id == "same-actor"
    assert entry.approver_id == "same-actor"
    assert verify(repo.all_entries()).valid is True


@pytest.mark.parametrize("repo_factory", REPO_FACTORIES)
def test_concurrent_appends_serialize_deterministically(
    repo_factory: RepoFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = repo_factory()
    real_compute = chain.compute_entry_hash
    first_entered = threading.Event()
    release_first = threading.Event()
    second_started = threading.Event()
    second_finished = threading.Event()
    call_count = 0
    call_count_lock = threading.Lock()

    def paused_compute(
        *,
        job_id: str,
        tenant_id: str,
        requester_id: str,
        approver_id: str,
        decision: str,
        recorded_at: datetime,
        prev_hash: str,
    ) -> str:
        nonlocal call_count
        with call_count_lock:
            call_count += 1
            is_first = call_count == 1
        if is_first:
            first_entered.set()
            assert release_first.wait(timeout=5.0), "first append was never released"
        assert decision in ("approved", "rejected")
        return real_compute(
            job_id=job_id,
            tenant_id=tenant_id,
            requester_id=requester_id,
            approver_id=approver_id,
            decision=decision,
            recorded_at=recorded_at,
            prev_hash=prev_hash,
        )

    monkeypatch.setattr(chain, "compute_entry_hash", paused_compute)

    results: list[AuditEntry | None] = [None, None]
    errors: list[BaseException] = []

    def worker_one() -> None:
        try:
            results[0] = repo.append(_make_draft(approver_id="approver-1"))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    def worker_two() -> None:
        try:
            second_started.set()
            results[1] = repo.append(
                _make_draft(
                    approver_id="approver-2",
                    recorded_at=BASE_TIME + timedelta(seconds=1),
                )
            )
            second_finished.set()
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    t1 = threading.Thread(target=worker_one)
    t2 = threading.Thread(target=worker_two)
    t1.start()
    assert first_entered.wait(timeout=5.0), "first append never entered hash computation"

    t2.start()
    assert second_started.wait(timeout=5.0), "second append never started"
    assert not second_finished.wait(timeout=0.05), "second append completed before first finished"

    release_first.set()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)

    assert not errors, f"unexpected worker errors: {errors}"
    assert results[0] is not None
    assert results[1] is not None

    entries = repo.all_entries()
    assert len(entries) == 2
    assert entries[0].prev_hash != entries[1].prev_hash
    assert entries[1].prev_hash == entries[0].entry_hash
    report = verify(entries)
    assert report.valid is True
    assert report.entry_count == 2


@pytest.mark.parametrize("repo_factory", REPO_FACTORIES)
def test_twenty_concurrent_threads_produce_valid_chain(repo_factory: RepoFactory) -> None:
    repo = repo_factory()
    thread_count = 20
    barrier = threading.Barrier(thread_count)

    def append_one(idx: int) -> AuditEntry:
        barrier.wait(timeout=5.0)
        return repo.append(
            _make_draft(
                job_id=f"00000000-0000-4000-8000-{idx:012d}",
                approver_id=f"approver-{idx}",
                recorded_at=BASE_TIME + timedelta(seconds=idx),
            )
        )

    with ThreadPoolExecutor(max_workers=thread_count) as pool:
        futures = [pool.submit(append_one, idx) for idx in range(thread_count)]
        appended = [f.result(timeout=10.0) for f in futures]

    assert len(appended) == thread_count
    entries = repo.all_entries()
    assert len(entries) == thread_count
    report = verify(entries)
    assert report.valid is True
    assert report.entry_count == thread_count
    assert report.first_invalid_index is None
