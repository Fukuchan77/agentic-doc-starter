"""Pure job status state machine and transition validation."""

from __future__ import annotations

from types import MappingProxyType
from typing import TYPE_CHECKING

from app.errors import DomainError
from app.models.jobs import ErrorCode, JobStatus

if TYPE_CHECKING:
    from collections.abc import Mapping

TERMINAL_STATUSES: frozenset[JobStatus] = frozenset(
    {
        JobStatus.COMPLETED,
        JobStatus.REJECTED,
        JobStatus.EXPIRED,
        JobStatus.FAILED,
    }
)

ALLOWED_TRANSITIONS: Mapping[JobStatus, frozenset[JobStatus]] = MappingProxyType(
    {
        JobStatus.QUEUED: frozenset({JobStatus.PARSING, JobStatus.FAILED}),
        JobStatus.PARSING: frozenset({JobStatus.ANALYZING, JobStatus.FAILED}),
        JobStatus.ANALYZING: frozenset({JobStatus.AWAITING_APPROVAL, JobStatus.FAILED}),
        JobStatus.AWAITING_APPROVAL: frozenset(
            {
                JobStatus.COMPLETED,
                JobStatus.REJECTED,
                JobStatus.EXPIRED,
                JobStatus.FAILED,
            }
        ),
        JobStatus.COMPLETED: frozenset(),
        JobStatus.REJECTED: frozenset(),
        JobStatus.EXPIRED: frozenset(),
        JobStatus.FAILED: frozenset(),
    }
)


def is_terminal(status: JobStatus) -> bool:
    """Return True if the job status is terminal and cannot leave its state."""
    return status in TERMINAL_STATUSES


def can_transition(current: JobStatus, target: JobStatus) -> bool:
    """Return True if transitioning from ``current`` to ``target`` is permitted.

    Re-applying the same status on a terminal state is idempotent and permitted.
    """
    if current in TERMINAL_STATUSES and current == target:
        return True
    return target in ALLOWED_TRANSITIONS[current]


def validate_transition(current: JobStatus, target: JobStatus) -> bool:
    """Validate a job status transition and report whether the status changes.

    Returns:
        ``True`` when the transition changes the status to ``target``, or
        ``False`` when re-applying the same terminal status (idempotent no-op).

    Raises:
        DomainError: With HTTP 409 and ``INVALID_STATUS_TRANSITION`` if the
            transition is not permitted.
    """
    if current in TERMINAL_STATUSES and current == target:
        return False
    if target in ALLOWED_TRANSITIONS[current]:
        return True
    raise DomainError(
        code=ErrorCode.INVALID_STATUS_TRANSITION,
        status=409,
        message=f"Cannot transition job from '{current}' to '{target}'.",
    )
