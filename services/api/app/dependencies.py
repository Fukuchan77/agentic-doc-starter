"""FastAPI dependency providers backed by per-application state."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import Request  # noqa: TC002 - evaluated at runtime by FastAPI dependency injection

if TYPE_CHECKING:
    from app.auth.guard import AccessGuard
    from app.config.settings import Settings
    from app.hitl.ledger import InMemoryAuditLedger


def get_settings(request: Request) -> Settings:
    """Return the Settings instance bound to the current application."""
    settings: Settings = request.app.state.settings
    return settings


def get_access_guard(request: Request) -> AccessGuard:
    """Return the AccessGuard instance bound to the current application."""
    guard: AccessGuard = request.app.state.access_guard
    return guard


def get_ledger(request: Request) -> InMemoryAuditLedger:
    """Return the audit ledger bound to the current application."""
    ledger: InMemoryAuditLedger = request.app.state.ledger
    return ledger
