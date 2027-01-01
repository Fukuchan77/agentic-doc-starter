"""RequestContext model and FastAPI authorization dependencies."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from fastapi import Request  # noqa: TC002 - evaluated at runtime by FastAPI dependency injection

from app.errors import DomainError
from app.models.jobs import ErrorCode

if TYPE_CHECKING:
    from collections.abc import Callable

    from app.auth.guard import AccessGuard

Role = Literal["requester", "approver", "workflow"]


@dataclass(frozen=True, slots=True)
class RequestContext:
    """Authenticated caller identity and roles used as the sole authorization input."""

    tenant_id: str
    actor_id: str
    roles: frozenset[Role]


def require_context(*required_roles: Role) -> Callable[[Request], RequestContext]:
    """Build a FastAPI dependency that authenticates and authorizes the caller.

    When one or more roles are specified, the caller must hold at least one of them.
    """

    def _dependency(request: Request) -> RequestContext:
        guard: AccessGuard = request.app.state.access_guard
        ctx = guard.authenticate(request.headers)
        if required_roles and not any(role in ctx.roles for role in required_roles):
            raise DomainError(
                code=ErrorCode.FORBIDDEN_ROLE,
                status=403,
                message="Caller lacks a required role for this operation.",
            )
        return ctx

    return _dependency


def ensure_same_tenant(ctx: RequestContext, tenant_id: str) -> None:
    """Verify that a payload tenant matches the authenticated caller's tenant."""
    if ctx.tenant_id != tenant_id:
        raise DomainError(
            code=ErrorCode.TENANT_MISMATCH,
            status=403,
            message="Request tenant does not match authenticated caller tenant.",
        )
