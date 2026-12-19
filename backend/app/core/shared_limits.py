"""Rate limits and single-use answers shared by every API process (scheduled work, DECISIONS:
"a shared store for the public form's rate limiter and its used bot-challenge answers").

One interface, two stores, picked in one place (`limit_store`):
- **memory** (the default): this process's memory, as before; enough while every environment
  runs the API as one process.
- **postgres** (`SHARED_LIMITS=postgres`): Anand's functions, so counts and used answers hold
  across processes and restarts. **STAND-IN SIGNATURES** until his migration lands (#85,
  7432430607): `admin.rate_limit_hit(bucket, key_hash, max_hits, window_s) RETURNS int` (seconds
  to wait, 0 when allowed; a refused hit is not counted), `admin.rate_limit_peek(bucket,
  key_hash, max_hits, window_s) RETURNS int` (the same answer without counting) and
  `admin.claim_once(kind, key_hash, owner, expires_at) RETURNS boolean` (true when new, or
  already claimed by the same owner). All SECURITY DEFINER, with no clinic set; set the setting
  only once they exist.

Keys are never typed values: callers pass HMACs, signatures or IDs, so no login, email or
number reaches the table.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Protocol

from fastapi import FastAPI
from sqlalchemy import text

from app.core.config import Settings

if TYPE_CHECKING:  # db builds on settings; public_form (which uses this) is imported early
    from app.core.db import Database

MAX_TRACKED = 100_000  # the memory store's counters and claims at most; the oldest go first


class LimitStore(Protocol):
    async def hit(self, scope: str, key: str, limit: int, window_s: int) -> int | None:
        """Counts one use in a fixed window; None within the limit, else seconds to wait. A
        refused use is not counted."""
        ...

    async def peek(self, scope: str, key: str, limit: int, window_s: int) -> int | None:
        """Like `hit` without counting: None while the window has room for one more use."""
        ...

    async def claim_once(self, kind: str, key: str, owner: str | None,
                         expires_at: float) -> bool:
        """True the first time `key` is claimed (until `expires_at`, epoch seconds), or again
        by the same non-empty `owner` (a retried request); False otherwise."""
        ...


class MemoryLimitStore:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._windows: OrderedDict[tuple[str, str], tuple[float, int]] = OrderedDict()
        self._claims: OrderedDict[tuple[str, str], tuple[float, str | None]] = OrderedDict()

    def _window(self, scope: str, key: str, window_s: int) -> tuple[float, float, int]:
        now = self._clock()
        started, count = self._windows.get((scope, key), (now, 0))
        if now - started >= window_s:
            started, count = now, 0
        return now, started, count

    async def hit(self, scope: str, key: str, limit: int, window_s: int) -> int | None:
        now, started, count = self._window(scope, key, window_s)
        if count >= limit:  # refused: not counted
            return max(1, int(started + window_s - now + 0.999))
        self._windows[(scope, key)] = (started, count + 1)
        self._windows.move_to_end((scope, key))
        while len(self._windows) > MAX_TRACKED:
            self._windows.popitem(last=False)
        return None

    async def peek(self, scope: str, key: str, limit: int, window_s: int) -> int | None:
        now, started, count = self._window(scope, key, window_s)
        return max(1, int(started + window_s - now + 0.999)) if count >= limit else None

    async def claim_once(self, kind: str, key: str, owner: str | None,
                         expires_at: float) -> bool:
        now = self._clock()
        for found, (expires, _) in list(self._claims.items()):
            if expires > now:
                break
            del self._claims[found]
        claimed = self._claims.get((kind, key))
        if claimed is not None and claimed[0] > now:
            return owner is not None and claimed[1] == owner
        self._claims[(kind, key)] = (expires_at, owner)
        while len(self._claims) > MAX_TRACKED:
            self._claims.popitem(last=False)
        return True


_HIT = text("SELECT admin.rate_limit_hit(:bucket, :key_hash, :max_hits, :window_s)")
_PEEK = text("SELECT admin.rate_limit_peek(:bucket, :key_hash, :max_hits, :window_s)")
_CLAIM = text("SELECT admin.claim_once(:kind, :key_hash, :owner, :expires_at)")


class SqlLimitStore:
    """Each call in its own short transaction, as shri_app with no clinic set."""

    def __init__(self, db: Database) -> None:
        self._db = db

    async def hit(self, scope: str, key: str, limit: int, window_s: int) -> int | None:
        async with self._db.sessions() as s:
            wait = (await s.execute(_HIT, {"bucket": scope, "key_hash": key,
                                           "max_hits": limit, "window_s": window_s})
                    ).scalar_one()
            await s.commit()
        return int(wait) if wait else None

    async def peek(self, scope: str, key: str, limit: int, window_s: int) -> int | None:
        async with self._db.sessions() as s:
            wait = (await s.execute(_PEEK, {"bucket": scope, "key_hash": key,
                                            "max_hits": limit, "window_s": window_s})
                    ).scalar_one()
        return int(wait) if wait else None

    async def claim_once(self, kind: str, key: str, owner: str | None,
                         expires_at: float) -> bool:
        async with self._db.sessions() as s:
            claimed = (await s.execute(_CLAIM, {
                "kind": kind, "key_hash": key, "owner": owner,
                "expires_at": datetime.fromtimestamp(expires_at, UTC)})).scalar_one()
            await s.commit()
        return bool(claimed)


def limit_store(settings: Settings, db: Database | None) -> LimitStore:
    """The one place that picks the store (see the module docstring)."""
    if settings.shared_limits == "postgres":
        if db is None:
            raise RuntimeError("SHARED_LIMITS=postgres needs the database (DATABASE_URL)")
        return SqlLimitStore(db)
    return MemoryLimitStore()


STATE = "limit_store"


def register(app: FastAPI, settings: Settings) -> None:
    """One store per app, after the database: the public forms and the per-role feature limits
    use it (role_features.set_limit_store)."""
    from app.core import role_features  # it imports this module

    store = limit_store(settings, getattr(app.state, "db", None))
    setattr(app.state, STATE, store)
    role_features.set_limit_store(store)
