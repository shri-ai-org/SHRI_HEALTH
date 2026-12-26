"""Per-user request limits for routes that burst by design (D132: the viewer's DICOMweb route).

A study opens with hundreds of frame requests in seconds, so nginx's per-IP sign-in and form
limits don't fit, and each viewing is already audited once. This caps a runaway client instead:
``Depends(per_user_limit(scope, per_minute))`` answers ``429 rate-limited`` with ``Retry-After``
once the signed-in user has made ``per_minute`` requests in the current minute.

- **Keyed by the user's ID only**, never a typed value, a token or a cookie.
- **Counted in this process's memory**, never the shared database store: a database write per
  frame would cost more than the frames, and an approximate cap is enough for a runaway client.
  Every environment runs the API as one process (DECISIONS, scheduled work); with more, each
  process counts its own requests, so the cap only grows by the number of processes.
- A refused request is not counted (as the shared stores).

The viewer's limit is about 3,000 requests a minute per user (Vimal, #631, 15 Dec):
``Depends(imaging_viewer_limit)`` on the DICOMweb route.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends

from app.core.deps import CurrentUser, current_user
from app.core.errors import AppError
from app.core.shared_limits import MemoryLimitStore

MINUTE = 60

#: The viewer's DICOMweb route (D132): well above one study's burst (Vimal, #631).
IMAGING_VIEWER_PER_MINUTE = 3000


class UserRateLimited(AppError):
    default_code = "rate-limited"


_store = MemoryLimitStore()


def reset() -> None:
    """Forgets every count (tests)."""
    global _store
    _store = MemoryLimitStore()


def per_user_limit(scope: str, per_minute: int) -> Callable[..., Awaitable[None]]:
    """A dependency that allows ``per_minute`` requests per user per minute in ``scope``."""
    if not scope or per_minute < 1:
        raise ValueError("a per-user limit needs a scope and at least one request a minute")

    async def limit(user: Annotated[CurrentUser, Depends(current_user)]) -> None:
        wait = await _store.hit(f"user-limit:{scope}", str(user.id), per_minute, MINUTE)
        if wait is not None:
            raise UserRateLimited("Too many requests; try again shortly",
                                  headers={"Retry-After": str(wait)})

    return limit


imaging_viewer_limit = per_user_limit("imaging-viewer", IMAGING_VIEWER_PER_MINUTE)
