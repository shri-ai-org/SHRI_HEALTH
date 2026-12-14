"""Per-role feature switches and per-user hourly limits, enforced on the server (D125).

D125: "The admin portal has a switch per feature and per role (like the AI switch), enforced on
the server", and "A user may run 30 history searches an hour". An endpoint for such a feature
takes both its permission and the feature's gate:

    @router.post(..., dependencies=[Depends(require("<permission>")),
                                    Depends(require_feature("history-search"))])

- **The switch:** the clinic's setting decides which roles may use the feature. A user none of
  whose roles is switched on gets the same `403 permission-denied` as a missing permission, and
  the refusal is audited (`access-denied`, category `security`) like one.
- **The limit:** a feature with an hourly limit counts each allowed use per user; past it the
  answer is `429 rate-limited` with `Retry-After`. Counted in the shared limit store
  (core/shared_limits.py): this process's memory, or Postgres with SHARED_LIMITS=postgres.

**Where the switches come from:** `StoredSwitches`, registered at startup, reads the clinic's
row in `admin.ai_feature_setting` (Anand's migration 0035; saved by the admin's AI settings,
modules/ai/settings.py). The clinic's own setting wins: its stored roles when it has some; D125's
defaults (MD, APP, RN and MA) when it never set the feature or stored no roles. Whether the
clinic switched the whole feature off is the AI settings' own check (`ensure_enabled`), which
the endpoints run as well; this gate answers only "which roles". A failed read is a `500`, never
the defaults. Without a database (unit tests) `DefaultSwitches` answers every clinic with the
defaults.
"""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any, Protocol
from uuid import UUID

from fastapi import Depends, FastAPI, Request
from sqlalchemy import text

from app.core import audit
from app.core.config import Settings
from app.core.db import Database
from app.core.deps import CurrentUser, current_user
from app.core.errors import AppError, Forbidden
from app.core.shared_limits import LimitStore, MemoryLimitStore

HOUR = 3600

#: Each feature's default roles (D125: "the clinical roles MD, APP, RN and MA by default; FD, ADM
#: and billing are off"). A feature must be listed here to be gated.
FEATURE_DEFAULTS: dict[str, frozenset[str]] = {
    "history-search": frozenset({"MD", "APP", "RN", "MA"}),
    # The assistant (the AI bubble, D128): on by default for the clinical roles; FD, ADM and
    # billing only when the clinic's admin switches it on for them. (FD keeps
    # chart-questions:create for createChartQuestion's scheduling answers.)
    "assistant": frozenset({"MD", "APP", "RN", "MA"}),
}

#: Uses per user per hour, for the features that have a limit (D125: 30 history searches).
HOURLY_LIMITS: dict[str, int] = {"history-search": 30}


class RoleSwitches(Protocol):
    async def enabled_roles(self, tenant_id: UUID, feature: str) -> frozenset[str] | None:
        """The roles the clinic switched this feature on for; None: the clinic never set it,
        so the feature's defaults apply."""
        ...


class DefaultSwitches:
    """The stand-in: no clinic has set anything yet, so every clinic gets the defaults."""

    async def enabled_roles(self, tenant_id: UUID, feature: str) -> frozenset[str] | None:
        return None


_STORED = text("SELECT roles FROM admin.ai_feature_setting "
               "WHERE tenant_id = :tenant AND feature = :feature")


class StoredSwitches:
    """The clinic's saved switch (see the module docstring), read as shri_app in a session
    scoped to that clinic, so row security keeps every other clinic's rows out."""

    def __init__(self, db: Database) -> None:
        self._db = db

    async def enabled_roles(self, tenant_id: UUID, feature: str) -> frozenset[str] | None:
        async with self._db.system_session(tenant_id) as session:
            roles = (await session.execute(_STORED, {"tenant": tenant_id, "feature": feature})
                     ).scalar_one_or_none()
        return frozenset(roles) if roles else None


class FeatureRateLimited(AppError):
    default_code = "rate-limited"


_switches: RoleSwitches = DefaultSwitches()
_limits: LimitStore = MemoryLimitStore()


def set_switches(switches: RoleSwitches) -> None:
    """Puts the clinic switch store in place (startup's register; tests)."""
    global _switches
    _switches = switches


def reset_limits() -> None:
    """Forgets every count (tests)."""
    set_limit_store(MemoryLimitStore())


def set_limit_store(store: LimitStore) -> None:
    """Where the hourly counts are kept (core/shared_limits.py; the app sets it at startup)."""
    global _limits
    _limits = store


async def allowed_roles(tenant_id: UUID, feature: str) -> frozenset[str]:
    chosen = await _switches.enabled_roles(tenant_id, feature)
    return FEATURE_DEFAULTS[feature] if chosen is None else chosen


def require_feature(feature: str) -> Callable[..., Coroutine[Any, Any, CurrentUser]]:
    """The feature's gate (see the module docstring). Unknown names fail at import time."""
    if feature not in FEATURE_DEFAULTS:
        raise ValueError(f"Unknown feature {feature!r}: add it to FEATURE_DEFAULTS")

    async def check(request: Request, user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if not user.roles & await allowed_roles(user.organization_id, feature):
            await audit.record_denial(request, user, f"the {feature} feature for this role")
            raise Forbidden(f"The {feature} feature is off for your role")
        if feature in HOURLY_LIMITS:
            wait = await _limits.hit(f"feature:{feature}", str(user.id),
                                     HOURLY_LIMITS[feature], HOUR)
            if wait is not None:
                raise FeatureRateLimited(f"Too many {feature} requests; try again later",
                                         headers={"Retry-After": str(wait)})
        return user

    check.__name__ = f"require_feature_{feature.replace('-', '_')}"
    return check


def register(app: FastAPI, settings: Settings) -> None:
    """The clinic's saved switches, after the database: StoredSwitches with one, else the
    defaults (an app without a database answers 503 on any endpoint that needs it)."""
    db = getattr(app.state, "db", None)
    set_switches(StoredSwitches(db) if db is not None else DefaultSwitches())
