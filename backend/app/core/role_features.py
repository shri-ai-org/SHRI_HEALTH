"""Per-role feature switches and per-user hourly limits, enforced on the server (D125).

D125: "The admin portal has a switch per feature and per role (like the AI switch), enforced on
the server", and "A user may run 30 history searches an hour". An endpoint for such a feature
takes both its permission and the feature's gate:

    @router.post(..., dependencies=[Depends(require("<permission>")),
                                    Depends(require_feature("history-search"))])

- **The switch:** the clinic's setting decides which roles may use the feature. A user none of
  whose roles is switched on gets the same `403 permission-denied` as a missing permission, and
  the refusal is audited (`access-denied`, category `security`) like one.
- **The limit:** a feature with an hourly limit allows so many uses per user an hour; past it
  the answer is `429 rate-limited` with `Retry-After`. Counted in the shared limit store
  (core/shared_limits.py): this process's memory, or Postgres with SHARED_LIMITS=postgres.
  **What counts (D125, amended 11 Dec):** a history search counts when it succeeds
  (`searchPatientsByHistory`, counted after the endpoint returns its page); the translation
  never counts; refused (403, 429) and failed requests never count. Those operations only check
  that the hour still has room. **Later pages still count** until the page cursor is bound to
  its search (core's signed cursors, T22): today a cursor is not tied to a search, so an
  uncounted later page could stand in for a new one. Any other use of a limited
  feature (the assistant's history search) counts at the gate, as before. The limit is 300 an
  hour on a demo server (`SHRI_DEMO=true`, never in production), where the team shares the
  demo logins; 30 everywhere else.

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

from fastapi import BackgroundTasks, Depends, FastAPI, Request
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
    # Stroke CT analyses, research use only (D133, #647): the roles that hold imaging-analyses:*.
    # A role switched off gets 403 and sees nothing (D125).
    "imaging-analysis": frozenset({"MD", "APP", "RN"}),
}

#: Uses per user per hour, for the features that have a limit (D125: 30 history searches).
HOURLY_LIMITS: dict[str, int] = {"history-search": 30}
#: The same on a demo server (SHRI_DEMO=true outside production; D125 amended 11 Dec).
DEMO_HOURLY_LIMITS: dict[str, int] = {"history-search": 300}

#: Operations that count once per successful request, after the endpoint returns.
COUNTED_ON_SUCCESS: frozenset[str] = frozenset({"searchPatientsByHistory"})
#: Operations that only check the hour still has room and never count.
NEVER_COUNTED: frozenset[str] = frozenset({"createHistorySearchTranslation"})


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
_demo_limits = False


def set_switches(switches: RoleSwitches) -> None:
    """Puts the clinic switch store in place (startup's register; tests)."""
    global _switches
    _switches = switches


def reset_limits() -> None:
    """Forgets every count and goes back to the non-demo limits (tests)."""
    global _demo_limits
    _demo_limits = False
    set_limit_store(MemoryLimitStore())


def hourly_limit(feature: str) -> int:
    """The feature's uses per user per hour here (KeyError: the feature has no limit)."""
    return (DEMO_HOURLY_LIMITS if _demo_limits else HOURLY_LIMITS)[feature]


def _operation(request: Request) -> str | None:
    return getattr(request.scope.get("route"), "operation_id", None)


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

    async def check(request: Request, user: CurrentUser = Depends(current_user),
                    after: BackgroundTasks = None) -> CurrentUser:  # type: ignore[assignment]
        """`after` is FastAPI's: its tasks run only once the endpoint has returned its answer,
        never after an error. Called directly (the assistant), there is none."""
        if not user.roles & await allowed_roles(user.organization_id, feature):
            await audit.record_denial(request, user, f"the {feature} feature for this role")
            raise Forbidden(f"The {feature} feature is off for your role")
        if feature in HOURLY_LIMITS:
            scope, key, limit = f"feature:{feature}", str(user.id), hourly_limit(feature)
            operation = _operation(request)
            if operation in COUNTED_ON_SUCCESS or operation in NEVER_COUNTED:
                wait = await _limits.peek(scope, key, limit, HOUR)
                if wait is None and after is not None and operation in COUNTED_ON_SUCCESS:
                    after.add_task(_limits.hit, scope, key, limit, HOUR)
            else:
                wait = await _limits.hit(scope, key, limit, HOUR)
            if wait is not None:
                raise FeatureRateLimited(f"Too many {feature} requests; try again later",
                                         headers={"Retry-After": str(wait)})
        return user

    check.__name__ = f"require_feature_{feature.replace('-', '_')}"
    return check


def register(app: FastAPI, settings: Settings) -> None:
    """The clinic's saved switches, after the database: StoredSwitches with one, else the
    defaults (an app without a database answers 503 on any endpoint that needs it)."""
    global _demo_limits
    db = getattr(app.state, "db", None)
    set_switches(StoredSwitches(db) if db is not None else DefaultSwitches())
    _demo_limits = settings.shri_demo and settings.environment != "production"
