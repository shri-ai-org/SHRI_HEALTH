"""Work that runs a little later, after the request's transaction commits (#635 W7; Vimal's
question on #85, 7733017509).

    run_after(db, timedelta(seconds=5), collect_job, name="imaging-analysis.collect",
              audit=Audited("update", "phi-write", "ImagingAnalysis", analysis_id, patient_id))

**For short follow-ups only** (seconds to minutes): the CT analysis itself stays in
shri-imaging-ai's own job queue (`/jobs`); W7 uses this only to look for the finished job and
store its result. There is nothing to reuse: the outbox's `next_attempt_at` is only the partner
worker's retry time, `enqueue` takes no delay and refuses anything but the D25 partners, and an
operation has no "run at" time.

- **Armed in the caller's transaction.** The work starts only if that transaction commits; a
  rollback drops it, so nothing runs for a request that failed. A savepoint (begin_nested())
  is not that transaction: its release or rollback changes nothing, so call run_after() outside
  a savepoint that may roll back.
- **It runs in a new session for the same clinic and user** (tenant_session, or system_session
  when the caller had no user), on the API's own role (shri_app, never elevated), with the
  request's correlation ID, in its own transaction that commits when the work returns. RLS
  applies as in the request: it sees only that clinic's rows.
- **Audited by core, fail closed.** There is no request, so the request's audit trail doesn't
  cover it: `audit=` says what the work does, and core writes that row in the work's own
  transaction, so the work's changes and its audit row commit together or not at all. A failed
  run rolls back and writes the same row with outcome `failure`.
- **`when`** is a delay (a timedelta from 0 to MAX_DELAY) or a time zone-aware moment; a moment
  already past runs at once. Anything else is a ValueError, raised before anything is armed.
- **Lost on a restart.** It lives in this process's memory: if the API restarts after the
  commit but before the work runs, the work never runs. So the work must be safe to repeat, and
  something else must also finish the job (W7: reading the analysis collects a finished job).
  Pending work is cancelled at shutdown.
- **Nothing about the work is logged** but its `name` and, on failure, the exception's type.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import FastAPI
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.audit import ACTIONS, insert_rows
from app.core.config import Settings
from app.core.db import (
    _CONTEXT_KEY,
    CORRELATION_SETTING,
    DATABASE_INFO_KEY,
    TENANT_ID_INFO_KEY,
    session_user_id,
)
from app.core.lifecycle import on_shutdown

log = logging.getLogger(__name__)

MAX_DELAY = timedelta(hours=1)
CATEGORIES = frozenset({"phi-read", "phi-write", "sign", "export", "security", "ai", "admin"})
NAME = re.compile(r"^[a-z][a-z0-9-]*(\.[a-z][a-z0-9-]*)*$")
Work = Callable[[AsyncSession], Awaitable[None]]

_PENDING = "shri_run_after_pending"
_LISTENING = "shri_run_after_listening"
_tasks: set[asyncio.Task[None]] = set()


@dataclass(frozen=True)
class Audited:
    """The work's audit row: what it does, to which record, for which patient. IDs only."""

    action: str
    category: str
    entity_type: str
    entity_id: UUID | None = None
    patient_id: UUID | None = None

    def __post_init__(self) -> None:
        if self.action not in ACTIONS:
            raise ValueError(f"run_after: action {self.action!r} is not an audit action")
        if self.category not in CATEGORIES:
            raise ValueError(f"run_after: category {self.category!r} is not an audit category")
        if not re.fullmatch(r"[A-Za-z][A-Za-z-]{0,63}", self.entity_type):
            raise ValueError("run_after: entity_type is a resource name")


@dataclass(frozen=True)
class _Planned:
    name: str
    audit: Audited
    due: float  # time.monotonic()
    database: Any  # app.core.db.Database
    tenant_id: UUID
    user_id: UUID | None
    correlation_id: str | None
    work: Work


def seconds_until(when: timedelta | datetime, now: datetime | None = None) -> float:
    """The wait `when` asks for, in seconds (0 for a moment already past). ValueError for a
    negative or too long delay, a moment without a time zone or too far ahead, or another type."""
    if isinstance(when, datetime):
        if when.tzinfo is None or when.utcoffset() is None:
            raise ValueError("run_after: a moment needs a time zone")
        delay = when - (now or datetime.now(UTC))
        if delay > MAX_DELAY:
            raise ValueError(f"run_after: at most {MAX_DELAY} ahead")
        return max(0.0, delay.total_seconds())
    if isinstance(when, timedelta):
        if when < timedelta(0) or when > MAX_DELAY:
            raise ValueError(f"run_after: a delay is 0 to {MAX_DELAY}")
        seconds = when.total_seconds()
        if math.isfinite(seconds):
            return seconds
    raise ValueError("run_after: `when` is a timedelta or a time zone-aware datetime")


def run_after(db: AsyncSession, when: timedelta | datetime, work: Work, *, name: str,
              audit: Audited) -> None:
    """Runs `work(session)` after `when`, once the caller's transaction commits. See above."""
    seconds = seconds_until(when)
    if not NAME.fullmatch(name):
        raise ValueError("run_after: name is lowercase words joined by - and .")
    if not isinstance(audit, Audited):
        raise ValueError("run_after: audit is an Audited")
    database, tenant_id = db.info.get(DATABASE_INFO_KEY), db.info.get(TENANT_ID_INFO_KEY)
    if database is None or tenant_id is None:
        raise RuntimeError("run_after() needs a clinic session (tenant_db)")
    context = db.info.get(_CONTEXT_KEY) or {}
    _arm(db.sync_session, _Planned(
        name=name, audit=audit, due=time.monotonic() + seconds, database=database,
        tenant_id=tenant_id,
        user_id=session_user_id(db), correlation_id=context.get(CORRELATION_SETTING) or None,
        work=work))


def _arm(session: Session, planned: _Planned) -> None:
    session.info.setdefault(_PENDING, []).append(planned)
    if not session.info.get(_LISTENING):
        session.info[_LISTENING] = True
        event.listen(session, "after_commit", _start_pending)
        event.listen(session, "after_rollback", _drop_pending)


def _start_pending(session: Session) -> None:
    if session.in_nested_transaction():
        # A SAVEPOINT's release (begin_nested()) fires after_commit too; only the request's own
        # commit counts, as for core's audit (audit.py).
        return
    pending: list[_Planned] = session.info.pop(_PENDING, [])
    for planned in pending:
        task = asyncio.get_running_loop().create_task(_run(planned))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)


def _drop_pending(session: Session) -> None:
    if session.in_nested_transaction():
        # A SAVEPOINT rolled back leaves the request's transaction open; its own commit or
        # rollback decides. So call run_after() outside a savepoint that may roll back.
        return
    session.info.pop(_PENDING, None)


def _audit_row(planned: _Planned, outcome: str) -> dict[str, Any]:
    audit = planned.audit
    return {
        "tenant_id": planned.tenant_id,
        "actor_type": "user" if planned.user_id is not None else "system",
        "actor_user_id": planned.user_id, "actor_display": None,
        "action": audit.action, "outcome": outcome, "category": audit.category,
        "entity_type": audit.entity_type,
        "entity_id": str(audit.entity_id) if audit.entity_id else None,
        "patient_id": audit.patient_id, "purpose_of_use": None, "reason": None,
        "source_ip": None, "user_agent": None, "correlation_id": planned.correlation_id,
    }


def _session(planned: _Planned) -> AsyncSession:
    database = planned.database
    if planned.user_id is not None:
        session: AsyncSession = database.tenant_session(
            planned.tenant_id, planned.user_id, planned.correlation_id)
        return session
    system: AsyncSession = database.system_session(planned.tenant_id, planned.correlation_id)
    return system


async def _write_audit(session: AsyncSession, planned: _Planned, outcome: str) -> None:
    row = _audit_row(planned, outcome)
    await session.run_sync(lambda s: insert_rows(s.connection(), [row]))


async def _run(planned: _Planned) -> None:
    await asyncio.sleep(max(0.0, planned.due - time.monotonic()))
    try:
        session = _session(planned)
        async with session, session.begin():
            await planned.work(session)
            await _write_audit(session, planned, "success")  # commits with the work, or neither
    except Exception as exc:  # noqa: BLE001  (never the exception's text: it may hold data)
        log.error("run_after %s failed: %s", planned.name, type(exc).__name__)
        try:
            failed = _session(planned)
            async with failed, failed.begin():
                await _write_audit(failed, planned, "failure")
        except Exception as audit_exc:  # noqa: BLE001
            log.error("run_after %s: its failure was not audited: %s", planned.name,
                      type(audit_exc).__name__)


async def cancel_pending() -> None:
    """Stops what hasn't finished (shutdown; tests)."""
    tasks = list(_tasks)
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


def register(app: FastAPI, settings: Settings) -> None:
    """Pending work needs the API's database; without one nothing can be armed or closed."""
    if getattr(app.state, "db", None) is not None:
        on_shutdown(app, cancel_pending)
