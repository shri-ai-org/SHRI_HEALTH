"""run_after on a real database: the work's new session carries the caller's clinic, user and
request ID (the settings RLS reads), commits on its own, and a rolled-back caller arms nothing.
Needs TEST_DATABASE_URL, migrated to head (app/db/tests/conftest.py). Skipped otherwise."""

import asyncio
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import run_after as deferred
from app.core.config import Settings
from app.core.db import Database
from app.core.run_after import run_after
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE, TEST_DATABASE_URL

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

SETTINGS = ("SELECT current_setting('app.current_tenant_id', true), "
            "current_setting('app.current_user_id', true), "
            "current_setting('app.correlation_id', true)")


async def test_the_work_runs_for_the_same_clinic_and_user_and_only_after_a_commit() -> None:
    database = Database(Settings(database_url=SecretStr(TEST_DATABASE_URL or "")))
    clinic, user, seen = uuid4(), uuid4(), []

    async def work(session: AsyncSession) -> None:
        seen.append(tuple((await session.execute(text(SETTINGS))).one()))

    try:
        async with database.tenant_session(clinic, user, "req-run-after") as db:
            async with db.begin():
                await db.execute(text("SELECT 1"))
                run_after(db, timedelta(0), work, name="imaging-analysis.collect")
            await db.execute(text("SELECT 1"))
            run_after(db, timedelta(0), work, name="imaging-analysis.collect")
            await db.rollback()
        for _ in range(50):
            if seen:
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.1)
        expected: Any = (str(clinic), str(user), "req-run-after")
        assert seen == [expected]
    finally:
        await deferred.cancel_pending()
        await database.dispose()
