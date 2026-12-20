"""run_after on a real database, as shri_app (never elevated): the work's new session carries
the caller's clinic, user and request ID; RLS keeps it inside that clinic (clinic B's rows stay
invisible to work for clinic A); its audit row commits with it; a rolled-back caller arms
nothing; a failed run writes a `failure` row and none of its changes. Synthetic data only.
Needs TEST_DATABASE_URL, migrated to head (app/db/tests/conftest.py). Skipped otherwise."""

import asyncio
import uuid
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import run_after as deferred
from app.core.config import Settings
from app.core.db import Database
from app.core.run_after import Audited, run_after
from app.db.tests.conftest import (  # noqa: F401  (fixtures)
    SKIP_WITHOUT_DATABASE,
    TEST_DATABASE_URL,
    admin_engine,
    make_tenant,
    switch_to_role,
)

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

SETTINGS = ("SELECT current_user, current_setting('app.current_tenant_id', true), "
            "current_setting('app.current_user_id', true), "
            "current_setting('app.correlation_id', true)")


def _user(admin: Engine, clinic: uuid.UUID) -> uuid.UUID:
    user = uuid.uuid4()
    with admin.begin() as c:
        c.execute(text("INSERT INTO admin.app_user (id, tenant_id, keycloak_subject, username, "
                       "display_name) VALUES (:i, :t, :s, :u, 'Test clinician (synthetic)')"),
                  {"i": user, "t": clinic, "s": str(uuid.uuid4()), "u": f"clin.{user.hex[:8]}"})
    return user


@pytest.fixture
def clinics(admin_engine: Engine) -> Iterator[dict[str, uuid.UUID]]:  # noqa: F811
    a, b = make_tenant(admin_engine), make_tenant(admin_engine)
    yield {"a": a, "b": b, "user_a": _user(admin_engine, a), "user_b": _user(admin_engine, b)}


def _audit(admin: Engine, clinic: uuid.UUID, correlation: str) -> list[Any]:
    with admin.connect() as c:
        return list(c.execute(text(
            "SELECT actor_type, actor_user_id, action, category, outcome, entity_type, "
            "correlation_id FROM audit.audit_event WHERE tenant_id = :t AND correlation_id = :c "
            "ORDER BY id"), {"t": clinic, "c": correlation}))


async def _wait(until: Any) -> None:
    for _ in range(60):
        if until():
            return
        await asyncio.sleep(0.05)


async def test_the_work_runs_as_the_same_clinic_and_user_inside_rls_and_is_audited(
        admin_engine: Engine, clinics: dict[str, uuid.UUID]) -> None:  # noqa: F811
    database = Database(Settings(database_url=SecretStr(TEST_DATABASE_URL or "")))
    switch_to_role(database.engine.sync_engine, "shri_app")
    a, b, user = clinics["a"], clinics["b"], clinics["user_a"]
    audit = Audited("read", "admin", "Organization")
    seen: list[Any] = []

    async def work(session: AsyncSession) -> None:
        settings = tuple((await session.execute(text(SETTINGS))).one())
        users = {r[0] for r in await session.execute(text(  # platform users (NULL) show to all
            "SELECT tenant_id FROM admin.app_user WHERE tenant_id IS NOT NULL"))}
        clinic_b = (await session.execute(text(
            "SELECT count(*) FROM admin.app_user WHERE tenant_id = :b"), {"b": b})).scalar_one()
        seen.append((settings, users, clinic_b))

    try:
        async with database.tenant_session(a, user, "req-run-after-a") as db:
            async with db.begin():
                await db.execute(text("SELECT 1"))
                run_after(db, timedelta(0), work, name="test.run-after", audit=audit)
            await db.execute(text("SELECT 1"))
            run_after(db, timedelta(0), work, name="test.run-after", audit=audit)
            await db.rollback()  # this one never runs
        await _wait(lambda: _audit(admin_engine, a, "req-run-after-a"))
        await asyncio.sleep(0.2)
        [(settings, users, clinic_b)] = seen
        assert settings == ("shri_app", str(a), str(user), "req-run-after-a")
        assert users == {a}  # only clinic A's rows, never clinic B's
        assert clinic_b == 0
        assert _audit(admin_engine, a, "req-run-after-a") == [
            ("user", user, "read", "admin", "success", "Organization", "req-run-after-a")]
        assert _audit(admin_engine, b, "req-run-after-a") == []
    finally:
        await deferred.cancel_pending()
        await database.dispose()


async def test_a_failed_run_keeps_none_of_its_changes_and_audits_the_failure(
        admin_engine: Engine, clinics: dict[str, uuid.UUID]) -> None:  # noqa: F811
    database = Database(Settings(database_url=SecretStr(TEST_DATABASE_URL or "")))
    switch_to_role(database.engine.sync_engine, "shri_app")
    a, user = clinics["a"], clinics["user_a"]

    async def work(session: AsyncSession) -> None:
        await session.execute(text("UPDATE admin.app_user SET display_name = 'Changed (synthetic)' "
                                   "WHERE id = :u"), {"u": user})
        raise LookupError("synthetic")

    try:
        async with database.tenant_session(a, user, "req-run-after-f") as db, db.begin():
            run_after(db, timedelta(0), work, name="test.run-after",
                      audit=Audited("update", "admin", "User", user))
        await _wait(lambda: _audit(admin_engine, a, "req-run-after-f"))
        assert [r[4] for r in _audit(admin_engine, a, "req-run-after-f")] == ["failure"]
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT display_name FROM admin.app_user WHERE id = :u"),
                             {"u": user}).scalar_one() == "Test clinician (synthetic)"
    finally:
        await deferred.cancel_pending()
        await database.dispose()
