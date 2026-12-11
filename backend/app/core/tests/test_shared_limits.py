"""The shared limit store (core/shared_limits.py): the memory store's windows and single-use
claims, the Postgres store's calls against a recording session (until Anand's functions land),
the choice by setting, and that the public forms and the per-role limits go through it. No
patient data: keys are synthetic."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from app.core.config import Settings
from app.core.shared_limits import MemoryLimitStore, SqlLimitStore, limit_store


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


async def test_a_fixed_window_then_the_wait() -> None:
    clock = Clock()
    store = MemoryLimitStore(clock)
    assert [await store.hit("s", "k", 2, 60) for _ in range(2)] == [None, None]
    assert await store.hit("s", "k", 2, 60) == 60
    assert await store.hit("s", "other", 2, 60) is None  # per key
    assert await store.hit("t", "k", 2, 60) is None  # per scope
    clock.now += 60
    assert await store.hit("s", "k", 2, 60) is None  # a new window


async def test_a_refused_hit_is_not_counted_and_peek_never_counts() -> None:
    clock = Clock()
    store = MemoryLimitStore(clock)
    assert await store.peek("s", "k", 2, 60) is None
    assert [await store.hit("s", "k", 2, 60) for _ in range(2)] == [None, None]
    assert await store.peek("s", "k", 2, 60) == 60
    for _ in range(5):
        assert await store.hit("s", "k", 2, 60) == 60
    clock.now += 30
    assert await store.peek("s", "k", 2, 60) == 30
    clock.now += 30
    assert [await store.peek("s", "k", 2, 60) for _ in range(5)] == [None] * 5
    assert [await store.hit("s", "k", 2, 60) for _ in range(2)] == [None, None]


async def test_a_claim_is_single_use_except_for_its_own_retry() -> None:
    clock = Clock()
    store = MemoryLimitStore(clock)
    expires = clock.now + 300
    assert await store.claim_once("bot-answer", "sig", "key-1", expires)
    assert await store.claim_once("bot-answer", "sig", "key-1", expires)  # the same request
    assert not await store.claim_once("bot-answer", "sig", "key-2", expires)
    assert not await store.claim_once("bot-answer", "sig", None, expires)
    assert await store.claim_once("other-kind", "sig", None, expires)
    clock.now = expires + 1
    assert await store.claim_once("bot-answer", "sig", "key-2", clock.now + 300)


async def test_without_an_owner_a_claim_never_repeats() -> None:
    store = MemoryLimitStore(Clock())
    assert await store.claim_once("k", "sig", None, 2e9)
    assert not await store.claim_once("k", "sig", None, 2e9)


class _Result:
    def __init__(self, value: Any) -> None:
        self.value = value

    def scalar_one(self) -> Any:
        return self.value


class FakeSession:
    def __init__(self, value: Any) -> None:
        self.value = value
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.committed = False

    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def execute(self, statement: Any, params: dict[str, Any]) -> _Result:
        self.calls.append((str(statement), params))
        return _Result(self.value)

    async def commit(self) -> None:
        self.committed = True


class FakeDatabase:
    def __init__(self, session: FakeSession) -> None:
        self.session = session

    def sessions(self) -> FakeSession:
        return self.session


def _sql(value: Any) -> tuple[SqlLimitStore, FakeSession]:
    session = FakeSession(value)
    return SqlLimitStore(FakeDatabase(session)), session  # type: ignore[arg-type]


async def test_the_postgres_store_calls_the_functions() -> None:
    store, session = _sql(0)
    assert await store.hit("public-form:ip", "abc", 20, 3600) is None
    [(sql, params)] = session.calls
    assert "admin.rate_limit_hit" in sql and session.committed
    assert params == {"bucket": "public-form:ip", "key_hash": "abc", "max_hits": 20,
                      "window_s": 3600}
    store, _ = _sql(42)
    assert await store.hit("public-form:ip", "abc", 20, 3600) == 42


async def test_the_postgres_claim_passes_owner_and_expiry() -> None:
    store, session = _sql(True)
    assert await store.claim_once("bot-answer", "sig", "key-1", 2_000_000_000)
    [(sql, params)] = session.calls
    assert "admin.claim_once" in sql
    assert params["owner"] == "key-1"
    assert params["expires_at"] == datetime.fromtimestamp(2_000_000_000, UTC)
    store, _ = _sql(False)
    assert not await store.claim_once("bot-answer", "sig", None, 2_000_000_000)


def test_the_store_is_chosen_by_setting() -> None:
    assert isinstance(limit_store(Settings(environment="test"), None), MemoryLimitStore)
    db = FakeDatabase(FakeSession(0))
    chosen = limit_store(Settings(environment="test", shared_limits="postgres"), db)  # type: ignore[arg-type]
    assert isinstance(chosen, SqlLimitStore)
    with pytest.raises(RuntimeError, match="needs the database"):
        limit_store(Settings(environment="test", shared_limits="postgres"), None)


class SpyStore:
    def __init__(self) -> None:
        self.hits: list[tuple[str, str, int, int]] = []
        self.claims: list[tuple[str, str, str | None]] = []

    async def hit(self, scope: str, key: str, limit: int, window_s: int) -> int | None:
        self.hits.append((scope, key, limit, window_s))
        return None

    async def peek(self, scope: str, key: str, limit: int, window_s: int) -> int | None:
        return None

    async def claim_once(self, kind: str, key: str, owner: str | None,
                         expires_at: float) -> bool:
        self.claims.append((kind, key, owner))
        return True


async def test_the_public_forms_count_through_the_store() -> None:
    from app.core.public_form import PublicFormGuards

    spy = SpyStore()
    guards = PublicFormGuards(Settings(environment="test", portal_origin="https://portal.test",
                                       public_form_secret="s" * 40), spy)
    assert await guards.retry_after("email", "hmac-of-an-address") is None
    assert spy.hits[0][:2] == ("public-form:email", "hmac-of-an-address")
    with pytest.raises(ValueError, match="Unknown rate-limit scope"):
        await guards.retry_after("nope", "k")
    assert not await guards.bot_check_passes("not-a-payload")
    assert spy.claims == []  # a wrong answer is never claimed


async def test_the_feature_limit_counts_through_the_store() -> None:
    from app.core import role_features

    spy = SpyStore()
    role_features.set_limit_store(spy)
    try:
        from app.core.tests.test_role_features import _app

        assert _app({"MD"}).get("/search").status_code == 200
        assert spy.hits == [("feature:history-search", spy.hits[0][1], 30, 3600)]
    finally:
        role_features.reset_limits()
