"""The runtime purge job (core/maintenance.py): it runs 0005's purge as shri_maintenance and
reports counts per table; it refuses to start without its database setting. The live test
logs in with the test database's own login and switches to shri_maintenance (SET ROLE), as the
database tests do, so no role password is needed."""

import os
from typing import Literal

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.maintenance import DEMO_PURGE_KEY, demo_purge_on, purge, purge_runtime_rows, run

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
live = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set")

# 0005's four; later migrations add more (portal sessions, invitations, pre-registrations, …).
TABLES = {"app_session", "idempotency_record", "event_log", "operation"}


async def test_it_refuses_to_start_without_its_database() -> None:
    with pytest.raises(SystemExit, match="MAINTENANCE_DATABASE_URL"):
        await run(Settings(environment="test"))


def test_the_setting_is_secret() -> None:
    settings = Settings(environment="test",
                        maintenance_database_url=SecretStr("postgresql+asyncpg://m:pw@db/x"))
    assert "pw" not in repr(settings) and "pw" not in str(settings.model_dump())


@live
async def test_the_purge_runs_as_shri_maintenance_and_reports_each_table() -> None:
    assert TEST_DATABASE_URL is not None
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            async with conn.begin():
                await conn.execute(text("SET LOCAL ROLE shri_maintenance"))
                assert (await conn.execute(text("SELECT current_user"))).scalar() \
                    == "shri_maintenance"
                counts = await purge_runtime_rows(conn)
                await conn.rollback()
    finally:
        await engine.dispose()
    assert TABLES <= set(counts)
    assert all(isinstance(n, int) and n >= 0 for n in counts.values())


@live
async def test_shri_maintenance_sees_no_table() -> None:
    assert TEST_DATABASE_URL is not None
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            async with conn.begin():
                await conn.execute(text("SET LOCAL ROLE shri_maintenance"))
                with pytest.raises(DBAPIError, match="permission denied"):
                    await conn.execute(text("SELECT count(*) FROM admin.app_session"))
                await conn.rollback()
    finally:
        await engine.dispose()


class _Result:
    def __init__(self, rows: list[tuple[str, int]] | None = None, scalar: int = 0) -> None:
        self._rows, self._scalar = rows or [], scalar

    def all(self) -> list[tuple[str, int]]:
        return self._rows

    def scalar_one(self) -> int:
        return self._scalar


class _FakeConn:
    """Records the SQL the job sends; answers like the two purge functions."""

    def __init__(self) -> None:
        self.sql: list[str] = []

    async def execute(self, stmt: object) -> _Result:
        sql = str(stmt)
        self.sql.append(sql)
        if "purge_demo_pre_registrations" in sql:
            return _Result(scalar=3)
        return _Result(rows=[("app_session", 2)])


def _demo(environment: Literal["test", "production"] = "test") -> Settings:
    # model_construct: the production case must not depend on other settings' validators.
    return Settings.model_construct(environment=environment, shri_demo=True)


def test_the_demo_purge_runs_only_on_a_demo_server_outside_production() -> None:
    assert demo_purge_on(_demo()) is True
    assert demo_purge_on(Settings(environment="test")) is False
    assert demo_purge_on(_demo("production")) is False


async def test_a_demo_server_runs_both_purges_and_reports_the_demo_count() -> None:
    conn = _FakeConn()
    counts = await purge(conn, _demo())  # type: ignore[arg-type]
    assert counts == {"app_session": 2, DEMO_PURGE_KEY: 3}
    assert "purge_expired_runtime_rows" in conn.sql[0]
    assert "purge_demo_pre_registrations" in conn.sql[1]


@pytest.mark.parametrize("settings", [Settings(environment="test"), _demo("production")])
async def test_elsewhere_the_demo_purge_is_never_called(settings: Settings) -> None:
    conn = _FakeConn()
    counts = await purge(conn, settings)  # type: ignore[arg-type]
    assert DEMO_PURGE_KEY not in counts
    assert not any("purge_demo_pre_registrations" in s for s in conn.sql)


@live
async def test_shri_maintenance_may_run_the_demo_purge() -> None:
    # 0054: EXECUTE for shri_maintenance; a no-op without the demo clinic's reset setting.
    assert TEST_DATABASE_URL is not None
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            async with conn.begin():
                await conn.execute(text("SET LOCAL ROLE shri_maintenance"))
                counts = await purge(conn, _demo())
                await conn.rollback()
    finally:
        await engine.dispose()
    assert TABLES <= set(counts)
    assert isinstance(counts[DEMO_PURGE_KEY], int) and counts[DEMO_PURGE_KEY] >= 0
