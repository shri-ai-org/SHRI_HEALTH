"""run_after (core/run_after.py, #635 W7): armed in the caller's transaction, so it runs only
after a commit and never after a rollback; a delay or a moment, a moment already past runs at
once, an invalid `when` is refused before anything is armed; the work gets a new session for the
same clinic and user; a failure logs only the name and the exception's type; shutdown stops what
is pending. No database: the caller's transaction is a real SQLAlchemy Session on Python's own
SQLite, and the new session is a stand-in. Synthetic data only."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.core import run_after as deferred
from app.core.db import (
    _CONTEXT_KEY,
    CORRELATION_SETTING,
    DATABASE_INFO_KEY,
    TENANT_ID_INFO_KEY,
    TENANT_SETTING,
    USER_SETTING,
)
from app.core.run_after import MAX_DELAY, Audited, run_after, seconds_until

CLINIC, USER, ANALYSIS, PATIENT = uuid4(), uuid4(), uuid4(), uuid4()
AUDIT = Audited("update", "phi-write", "ImagingAnalysis", ANALYSIS, PATIENT)


class Opened:
    """A stand-in for the work's new session: records what it was opened for and committed."""

    def __init__(self, tenant_id: UUID, user_id: UUID | None, correlation_id: str | None) -> None:
        self.opened_for = (tenant_id, user_id, correlation_id)
        self.committed = False
        self.audited: list[dict[str, Any]] = []

    async def __aenter__(self) -> "Opened":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    @asynccontextmanager
    async def begin(self) -> AsyncIterator[None]:
        yield
        self.committed = True

    async def run_sync(self, fn: Any) -> None:
        fn(SimpleNamespace(connection=lambda: self))


class Database:
    def __init__(self) -> None:
        self.opened: list[Opened] = []

    def tenant_session(self, tenant_id: UUID, user_id: UUID, correlation_id: str | None) -> Opened:
        self.opened.append(Opened(tenant_id, user_id, correlation_id))
        return self.opened[-1]

    def system_session(self, tenant_id: UUID, correlation_id: str | None) -> Opened:
        self.opened.append(Opened(tenant_id, None, correlation_id))
        return self.opened[-1]


def _caller(database: Database, user: UUID | None = USER) -> tuple[Any, Session]:
    """The request's session: tenant_db's clinic, user and request ID on the AsyncSession's
    info, and a real transaction underneath (SQLite, so core's set_config listener stays out)."""
    sync = Session(create_engine("sqlite://"))
    sync.execute(text("SELECT 1"))  # the transaction is open
    info = {TENANT_ID_INFO_KEY: CLINIC, DATABASE_INFO_KEY: database,
            _CONTEXT_KEY: {TENANT_SETTING: str(CLINIC), USER_SETTING: str(user) if user else "",
                           CORRELATION_SETTING: "req-1"}}
    caller: Any = SimpleNamespace(info=info, sync_session=sync)
    return caller, sync


@pytest.fixture(autouse=True)
async def _stop_pending(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    monkeypatch.setattr(deferred, "insert_rows", lambda opened, rows: opened.audited.extend(rows))
    yield
    await deferred.cancel_pending()


async def test_it_runs_after_the_commit_in_a_new_session_for_the_same_clinic_and_user() -> None:
    database, ran = Database(), []

    async def work(session: Any) -> None:
        ran.append(session)

    db, sync = _caller(database)
    run_after(db, timedelta(0), work, name="imaging-analysis.collect", audit=AUDIT)
    await asyncio.sleep(0.02)
    assert ran == []  # not before the caller's transaction commits
    sync.commit()
    await asyncio.sleep(0.02)
    [session] = ran
    assert session.opened_for == (CLINIC, USER, "req-1")
    assert session.committed
    [row] = session.audited  # written in the work's own transaction, before its commit
    assert row | {} == {
        "tenant_id": CLINIC, "actor_type": "user", "actor_user_id": USER, "actor_display": None,
        "action": "update", "outcome": "success", "category": "phi-write",
        "entity_type": "ImagingAnalysis", "entity_id": str(ANALYSIS), "patient_id": PATIENT,
        "purpose_of_use": None, "reason": None, "source_ip": None, "user_agent": None,
        "correlation_id": "req-1"}


async def test_a_rollback_drops_it() -> None:
    database, ran = Database(), []

    async def work(session: Any) -> None:
        ran.append(session)

    db, sync = _caller(database)
    run_after(db, timedelta(0), work, name="imaging-analysis.collect", audit=AUDIT)
    sync.rollback()
    sync.execute(text("SELECT 1"))
    sync.commit()  # a later commit on the same session doesn't bring it back
    await asyncio.sleep(0.02)
    assert ran == [] and database.opened == []


async def _around_a_savepoint(commit_outer: bool, rollback_inner: bool) -> tuple[int, int]:
    """How many runs before and after the request's own commit or rollback, when a savepoint
    (begin_nested(), as fhir_store and the portal's booking use) ends in between."""
    database, ran = Database(), []

    async def work(session: Any) -> None:
        ran.append(session)

    db, sync = _caller(database)
    run_after(db, timedelta(0), work, name="imaging-analysis.collect", audit=AUDIT)
    inner = sync.begin_nested()
    sync.execute(text("SELECT 1"))
    if rollback_inner:
        inner.rollback()
    else:
        inner.commit()
    await asyncio.sleep(0.02)
    before = len(ran)
    if commit_outer:
        sync.commit()
    else:
        sync.rollback()
    await asyncio.sleep(0.02)
    return before, len(ran)


@pytest.mark.parametrize(("commit_outer", "rollback_inner", "runs"), [
    (False, False, (0, 0)),  # a released savepoint, then the request rolls back: never runs
    (True, False, (0, 1)),   # a released savepoint, then the request commits: after the commit
    (True, True, (0, 1)),    # a savepoint rolled back, then the request commits: still runs
    (False, True, (0, 0)),   # a savepoint rolled back, then the request rolls back: never runs
])
async def test_a_savepoint_is_not_the_requests_commit_or_rollback(
        commit_outer: bool, rollback_inner: bool, runs: tuple[int, int]) -> None:
    assert await _around_a_savepoint(commit_outer, rollback_inner) == runs


async def test_it_waits_for_the_delay() -> None:
    database, ran = Database(), []

    async def work(session: Any) -> None:
        ran.append(session)

    db, sync = _caller(database)
    run_after(db, timedelta(milliseconds=150), work, name="imaging-analysis.collect", audit=AUDIT)
    sync.commit()
    await asyncio.sleep(0.05)
    assert ran == []
    await asyncio.sleep(0.2)
    assert len(ran) == 1


async def test_a_moment_already_past_runs_at_once() -> None:
    database, ran = Database(), []

    async def work(session: Any) -> None:
        ran.append(session)

    db, sync = _caller(database)
    run_after(db, datetime.now(UTC) - timedelta(minutes=5), work, name="imaging-analysis.collect",
              audit=AUDIT)
    sync.commit()
    await asyncio.sleep(0.02)
    assert len(ran) == 1
    assert seconds_until(datetime(2026, 12, 16, 9, 0, tzinfo=UTC),
                         now=datetime(2026, 12, 16, 10, 0, tzinfo=UTC)) == 0.0


@pytest.mark.parametrize("when", [
    timedelta(seconds=-1), MAX_DELAY + timedelta(seconds=1),
    datetime(2026, 12, 16, 9, 0),  # no time zone
    datetime(2099, 1, 1, tzinfo=UTC),  # more than MAX_DELAY ahead, whenever the suite runs
    5, 2.5, True, None, "5s",
])
async def test_an_invalid_when_is_refused_before_anything_is_armed(when: Any) -> None:
    database = Database()
    db, sync = _caller(database)

    async def work(session: Any) -> None:
        raise AssertionError("ran")

    with pytest.raises(ValueError, match="run_after"):
        run_after(db, when, work, name="imaging-analysis.collect", audit=AUDIT)
    sync.commit()
    await asyncio.sleep(0.02)
    assert database.opened == []


@pytest.mark.parametrize("name", ["", "Imaging", "imaging analysis", "imaging..collect", "-x"])
def test_the_name_is_checked(name: str) -> None:
    db, _ = _caller(Database())

    async def work(session: Any) -> None:
        return None

    with pytest.raises(ValueError, match="name"):
        run_after(db, timedelta(0), work, name=name, audit=AUDIT)


def test_it_needs_a_clinic_session() -> None:
    sync = Session(create_engine("sqlite://"))

    async def work(session: Any) -> None:
        return None

    with pytest.raises(RuntimeError, match="clinic session"):
        caller: Any = SimpleNamespace(info={}, sync_session=sync)
        run_after(caller, timedelta(0), work, name="imaging-analysis.collect", audit=AUDIT)


async def test_without_a_user_it_gets_a_system_session() -> None:
    database = Database()

    async def work(session: Any) -> None:
        return None

    db, sync = _caller(database, user=None)
    run_after(db, timedelta(0), work, name="imaging-analysis.collect", audit=AUDIT)
    sync.commit()
    await asyncio.sleep(0.02)
    assert [s.opened_for for s in database.opened] == [(CLINIC, None, "req-1")]
    assert [(r["actor_type"], r["actor_user_id"]) for r in database.opened[0].audited] == [
        ("system", None)]


async def test_a_failure_logs_only_the_name_and_the_type(caplog: pytest.LogCaptureFixture) -> None:
    database = Database()

    async def work(session: Any) -> None:
        raise LookupError("Kaia401 Lindgren118 1980-01-01")

    db, sync = _caller(database)
    with caplog.at_level(logging.ERROR, logger="app.core.run_after"):
        run_after(db, timedelta(0), work, name="imaging-analysis.collect", audit=AUDIT)
        sync.commit()
        await asyncio.sleep(0.02)
    assert caplog.messages == ["run_after imaging-analysis.collect failed: LookupError"]
    work_session, audit_session = database.opened
    assert not work_session.committed and work_session.audited == []
    assert audit_session.committed
    assert [r["outcome"] for r in audit_session.audited] == ["failure"]


@pytest.mark.parametrize("audit", [
    dict(action="collect", category="phi-write", entity_type="ImagingAnalysis"),
    dict(action="update", category="clinical", entity_type="ImagingAnalysis"),
    dict(action="update", category="phi-write", entity_type="imaging analysis"),
])
def test_the_audit_description_is_checked(audit: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="run_after"):
        Audited(**audit)


def test_the_audit_description_is_required() -> None:
    db, _ = _caller(Database())

    async def work(session: Any) -> None:
        return None

    with pytest.raises(ValueError, match="audit"):
        run_after(db, timedelta(0), work, name="imaging-analysis.collect",
                  audit={"action": "update"})  # type: ignore[arg-type]


async def test_shutdown_stops_what_is_pending() -> None:
    database, ran = Database(), []

    async def work(session: Any) -> None:
        ran.append(session)

    db, sync = _caller(database)
    run_after(db, timedelta(seconds=30), work, name="imaging-analysis.collect", audit=AUDIT)
    sync.commit()
    await asyncio.sleep(0.01)
    await deferred.cancel_pending()
    assert ran == [] and not deferred._tasks
