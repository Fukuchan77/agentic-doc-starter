"""Request authentication and authorization primitives for services/api."""

from __future__ import annotations

from app.auth.context import RequestContext, Role, ensure_same_tenant, require_context
from app.auth.guard import (
    AccessGuard,
    AuthenticationError,
    DevHeaderAccessGuard,
    StartupConfigurationError,
    build_access_guard,
)

__all__ = [
    "AccessGuard",
    "AuthenticationError",
    "DevHeaderAccessGuard",
    "RequestContext",
    "Role",
    "StartupConfigurationError",
    "build_access_guard",
    "ensure_same_tenant",
    "require_context",
]
