"""AccessGuard protocol, development header stub, and startup guard builder."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Protocol

from app.auth.context import RequestContext, Role
from app.errors import DomainError
from app.models.jobs import ErrorCode

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.config.settings import Settings

_HEADER_VALUE_RE = re.compile(r"\A[A-Za-z0-9_.@-]{1,128}\Z")
_ROLE_MAP: dict[str, Role] = {
    "requester": "requester",
    "approver": "approver",
    "workflow": "workflow",
}


class StartupConfigurationError(RuntimeError):
    """Raised when the application starts with an unsafe or missing AccessGuard."""


class AuthenticationError(DomainError):
    """Raised when request credentials are missing or fail validation."""

    def __init__(self, message: str = "Authentication credentials are missing or invalid.") -> None:
        super().__init__(
            code=ErrorCode.UNAUTHENTICATED,
            status=401,
            message=message,
        )


class AccessGuard(Protocol):
    """Pluggable authentication boundary that builds a RequestContext from headers."""

    def authenticate(self, headers: Mapping[str, str]) -> RequestContext:
        """Authenticate incoming request headers or raise AuthenticationError."""
        ...


def _normalize_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {key.lower(): value for key, value in headers.items()}


def _require_valid_identifier(normalized: dict[str, str], header_name: str) -> str:
    value = normalized.get(header_name)
    if value is None or not _HEADER_VALUE_RE.fullmatch(value):
        raise AuthenticationError
    return value


def _parse_roles(normalized: dict[str, str]) -> frozenset[Role]:
    raw_roles = normalized.get("x-dev-roles")
    if raw_roles is None or not raw_roles:
        raise AuthenticationError
    roles: set[Role] = set()
    for part in raw_roles.split(","):
        candidate = part.strip()
        if not candidate or not _HEADER_VALUE_RE.fullmatch(candidate):
            raise AuthenticationError
        role = _ROLE_MAP.get(candidate)
        if role is None:
            raise AuthenticationError
        roles.add(role)
    return frozenset(roles)


class DevHeaderAccessGuard:
    """Local-development AccessGuard stub reading X-Dev-* identity headers."""

    def authenticate(self, headers: Mapping[str, str]) -> RequestContext:
        """Parse and validate X-Dev-Tenant-Id, X-Dev-Actor-Id, and X-Dev-Roles."""
        normalized = _normalize_headers(headers)
        tenant_id = _require_valid_identifier(normalized, "x-dev-tenant-id")
        # The tenant becomes a blob path segment, so dot segments are refused here as well.
        if tenant_id == "." or ".." in tenant_id:
            raise AuthenticationError
        actor_id = _require_valid_identifier(normalized, "x-dev-actor-id")
        roles = _parse_roles(normalized)
        return RequestContext(tenant_id=tenant_id, actor_id=actor_id, roles=roles)


def build_access_guard(settings: Settings) -> AccessGuard:
    """Construct the configured AccessGuard or fail fast on unsafe configuration."""
    if settings.app_env == "local" and settings.access_guard == "dev_headers":
        return DevHeaderAccessGuard()
    if settings.app_env != "local" and settings.access_guard == "dev_headers":
        msg = (
            f"ACCESS_GUARD=dev_headers is prohibited when APP_ENV={settings.app_env}. "
            "Configure a production AccessGuard."
        )
        raise StartupConfigurationError(msg)
    msg = (
        f"No AccessGuard is configured for APP_ENV={settings.app_env}. "
        "Set ACCESS_GUARD=dev_headers in local development or inject an AccessGuard override."
    )
    raise StartupConfigurationError(msg)
