"""Per-user request limits (core/user_limits.py, D132): requests up to the limit pass, the next
answers 429 rate-limited with Retry-After and isn't counted, each user has their own count, the
minute starts again, and the viewer's limit is 3,000 a minute. No database: a signed-in user is
put in place directly. Synthetic data only."""

from collections.abc import Iterator
from uuid import UUID, uuid4

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core import user_limits
from app.core.deps import CurrentUser, current_user
from app.core.errors import install_error_handlers
from app.core.shared_limits import MemoryLimitStore
from app.core.user_limits import per_user_limit

CLINIC = uuid4()


class Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> Iterator[Clock]:
    ticking = Clock()
    monkeypatch.setattr(user_limits, "_store", MemoryLimitStore(clock=ticking))
    yield ticking
    user_limits.reset()


def _app(user_id: UUID, per_minute: int = 3) -> TestClient:
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/frames", dependencies=[Depends(per_user_limit("test-frames", per_minute))])
    async def frames() -> dict[str, str]:
        return {"ok": "yes"}

    user = CurrentUser(id=user_id, organization_id=CLINIC, roles=frozenset({"MD"}),
                       facility_ids=frozenset(), display_name="Kaia401 Lindgren118")
    app.dependency_overrides[current_user] = lambda: user
    return TestClient(app)


def test_requests_up_to_the_limit_pass_and_the_next_is_429_with_retry_after(
        clock: Clock) -> None:
    client = _app(uuid4())
    assert [client.get("/frames").status_code for _ in range(3)] == [200, 200, 200]
    clock.now += 20
    refused = client.get("/frames")
    assert refused.status_code == 429
    assert refused.json()["code"] == "rate-limited"
    assert refused.headers["Retry-After"] == "40"


def test_each_user_has_their_own_count() -> None:
    first, second = _app(uuid4()), _app(uuid4())
    for _ in range(3):
        first.get("/frames")
    assert first.get("/frames").status_code == 429
    assert second.get("/frames").status_code == 200


def test_the_minute_starts_again_and_a_refused_request_is_not_counted(clock: Clock) -> None:
    client = _app(uuid4())
    for _ in range(3):
        client.get("/frames")
    for _ in range(5):
        assert client.get("/frames").status_code == 429
    clock.now += 60
    assert [client.get("/frames").status_code for _ in range(4)] == [200, 200, 200, 429]


def test_the_key_is_the_users_id_only(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, str]] = []

    class Recording(MemoryLimitStore):
        async def hit(self, scope: str, key: str, limit: int, window_s: int) -> int | None:
            seen.append((scope, key))
            return await super().hit(scope, key, limit, window_s)

    monkeypatch.setattr(user_limits, "_store", Recording())
    user = uuid4()
    _app(user).get("/frames")
    assert seen == [("user-limit:test-frames", str(user))]


def test_the_viewers_limit_is_3000_a_minute() -> None:
    assert user_limits.IMAGING_VIEWER_PER_MINUTE == 3000
    client = _app(uuid4(), per_minute=user_limits.IMAGING_VIEWER_PER_MINUTE)
    assert all(client.get("/frames").status_code == 200 for _ in range(3000))
    assert client.get("/frames").status_code == 429


@pytest.mark.parametrize(("scope", "per_minute"), [("", 10), ("frames", 0)])
def test_a_limit_needs_a_scope_and_a_positive_count(scope: str, per_minute: int) -> None:
    with pytest.raises(ValueError, match="per-user limit"):
        per_user_limit(scope, per_minute)
