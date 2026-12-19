"""The runtime purge job (core/maintenance.py): it runs 0005's purge as shri_maintenance and
reports counts per table; it refuses to start without its database setting. The live test
logs in with the test database's own login and switches to shri_maintenance (SET ROLE), as the
database tests do, so no role password is needed."""

import os

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.maintenance import purge_runtime_rows, run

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
