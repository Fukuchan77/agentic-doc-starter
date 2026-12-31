"""Unit tests for the job status state machine and transition validation."""

from __future__ import annotations

import pytest

from app.errors import DomainError
from app.jobs.state_machine import (
    ALLOWED_TRANSITIONS,
    TERMINAL_STATUSES,
    can_transition,
    is_terminal,
    validate_transition,
)
from app.models.jobs import ErrorCode, JobStatus

EXPECTED_FORWARD_AND_FAILURE_TRANSITIONS: frozenset[tuple[JobStatus, JobStatus]] = frozenset(
    {
        (JobStatus.QUEUED, JobStatus.PARSING),
        (JobStatus.QUEUED, JobStatus.FAILED),
        (JobStatus.PARSING, JobStatus.ANALYZING),
        (JobStatus.PARSING, JobStatus.FAILED),
        (JobStatus.ANALYZING, JobStatus.AWAITING_APPROVAL),
        (JobStatus.ANALYZING, JobStatus.FAILED),
        (JobStatus.AWAITING_APPROVAL, JobStatus.COMPLETED),
        (JobStatus.AWAITING_APPROVAL, JobStatus.REJECTED),
        (JobStatus.AWAITING_APPROVAL, JobStatus.EXPIRED),
        (JobStatus.AWAITING_APPROVAL, JobStatus.FAILED),
    }
)

EXPECTED_TERMINAL_STATUSES: frozenset[JobStatus] = frozenset(
    {
        JobStatus.COMPLETED,
        JobStatus.REJECTED,
        JobStatus.EXPIRED,
        JobStatus.FAILED,
    }
)


def test_terminal_statuses_match_expected_set() -> None:
    assert TERMINAL_STATUSES == EXPECTED_TERMINAL_STATUSES
    for status in JobStatus:
        assert is_terminal(status) is (status in EXPECTED_TERMINAL_STATUSES)


def test_allowed_transitions_table_matches_expected_edges() -> None:
    actual_edges: set[tuple[JobStatus, JobStatus]] = {
        (src, dst) for src, targets in ALLOWED_TRANSITIONS.items() for dst in targets
    }
    assert actual_edges == EXPECTED_FORWARD_AND_FAILURE_TRANSITIONS


@pytest.mark.parametrize("current", list(JobStatus))
@pytest.mark.parametrize("target", list(JobStatus))
def test_all_64_status_pairs_match_transition_table(
    current: JobStatus,
    target: JobStatus,
) -> None:
    is_allowed_edge = (current, target) in EXPECTED_FORWARD_AND_FAILURE_TRANSITIONS
    is_terminal_noop = current in EXPECTED_TERMINAL_STATUSES and current == target

    assert can_transition(current, target) is (is_allowed_edge or is_terminal_noop)

    if is_allowed_edge:
        assert validate_transition(current, target) is True
    elif is_terminal_noop:
        assert validate_transition(current, target) is False
    else:
        with pytest.raises(DomainError) as exc_info:
            validate_transition(current, target)
        assert exc_info.value.code == ErrorCode.INVALID_STATUS_TRANSITION
        assert exc_info.value.status == 409


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (JobStatus.QUEUED, JobStatus.COMPLETED),
        (JobStatus.ANALYZING, JobStatus.COMPLETED),
        (JobStatus.COMPLETED, JobStatus.FAILED),
        (JobStatus.PARSING, JobStatus.QUEUED),
        (JobStatus.REJECTED, JobStatus.COMPLETED),
        (JobStatus.QUEUED, JobStatus.QUEUED),
    ],
)
def test_disallowed_transitions_raise_409_invalid_status_transition(
    current: JobStatus,
    target: JobStatus,
) -> None:
    with pytest.raises(DomainError) as exc_info:
        validate_transition(current, target)
    assert exc_info.value.code == ErrorCode.INVALID_STATUS_TRANSITION
    assert exc_info.value.status == 409
