"""The Postgres-backed password-help store (password_help_sql.py) against a recording session,
until Anand's admin.password_reset_request exists: what each call sends, the one-pending refusal
mapped to OpenRequestExists, nothing stored without its audit row, rows mapped back, and
store_for's choice. No patient data; the logins are fictional."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.exc import DBAPIError

from app.core.config import Settings
from app.core.password_help_sql import OPEN_CONSTRAINT, SqlPasswordResetStore
from app.core.password_help_store import (
    PURGE_AFTER,
    InMemoryPasswordResetStore,
    OpenRequestExists,
    ResetRequest,
    store_for,
)

NOW = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)
CLINIC = uuid4()


def _request(**changes: Any) -> ResetRequest:
    fields: dict[str, Any] = {
        "id": uuid4(), "tenant_id": CLINIC, "realm": "staff", "keycloak_subject": "kc-1",
        "requested_with_kind": "username", "requested_with_display": "demo.ma",
        "requested_at": NOW, "request_ip_prefix": "203.0.113.0/24", "status": "pending",
        "status_token_hash": "a" * 64, "expires_at": NOW + timedelta(hours=24), **changes}
    return ResetRequest(**fields)


def _mapping(row: ResetRequest) -> dict[str, Any]:
    return dict(row.__dict__)


class _Result:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def mappings(self) -> _Result:
        return self

    def first(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    def all(self) -> list[dict[str, Any]]:
        return self._rows


class _Constraint(Exception):
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.constraint_name = name


class FakeSession:
    def __init__(self, rows: list[dict[str, Any]] | None = None,
                 error: Exception | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.rows = rows or []
        self.error = error
        self.committed = False

    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def execute(self, statement: Any, params: dict[str, Any]) -> _Result:
        self.calls.append((str(statement), params))
        if self.error is not None:
            raise self.error
        return _Result(self.rows)

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        return None


class FakeDatabase:
    def __init__(self, session: FakeSession) -> None:
        self.session = session

    def sessions(self) -> FakeSession:
        return self.session


def _store(session: FakeSession) -> SqlPasswordResetStore:
    return SqlPasswordResetStore(FakeDatabase(session))  # type: ignore[arg-type]


async def _audit_ok(rows: list[dict[str, Any]]) -> None:
    return None


async def test_create_calls_the_function_after_the_audit_and_commits() -> None:
    session, written = FakeSession(), []

    async def audit(rows: list[dict[str, Any]]) -> None:
        written.append(rows)
        assert session.calls == []  # the audit row first

    request = _request()
    await _store(session).create(request, [{"row": 1}], audit)
    [(sql, params)] = session.calls
    assert "admin.create_password_reset_request" in sql
    assert params["token_hash"] == request.status_token_hash and params["realm"] == "staff"
    assert written == [[{"row": 1}]] and session.committed


async def test_nothing_is_stored_when_the_audit_row_cant_be_written() -> None:
    session = FakeSession()

    async def audit(rows: list[dict[str, Any]]) -> None:
        raise RuntimeError("audit down")

    with pytest.raises(RuntimeError):
        await _store(session).create(_request(), [], audit)
    assert session.calls == []


async def test_a_second_pending_request_is_open_request_exists() -> None:
    error = DBAPIError("INSERT", {}, _Constraint(OPEN_CONSTRAINT))
    session = FakeSession(error=error)
    with pytest.raises(OpenRequestExists):
        await _store(session).create(_request(), [], _audit_ok)
    assert not session.committed


async def test_another_database_error_is_not_hidden() -> None:
    session = FakeSession(error=DBAPIError("INSERT", {}, _Constraint("something_else")))
    with pytest.raises(DBAPIError):
        await _store(session).create(_request(), [], _audit_ok)


async def test_find_maps_the_row_back_or_none() -> None:
    row = _request()
    found = await _store(FakeSession([_mapping(row)])).find_by_token_hash(row.status_token_hash)
    assert found == row
    assert await _store(FakeSession()).find_by_token_hash("b" * 64) is None


async def test_the_administrators_calls_use_the_request_session_and_the_clinic() -> None:
    row = _request()
    db = FakeSession([_mapping(row)])
    store = _store(FakeSession())
    assert await store.list_for_clinic(db, CLINIC, "pending", NOW, 0, 25) == [row]  # type: ignore[arg-type]
    assert await store.get_for_clinic(db, CLINIC, row.id) == row  # type: ignore[arg-type]
    for _, params in db.calls:
        assert params["tenant"] == CLINIC


async def test_decide_updates_only_a_pending_unexpired_request() -> None:
    row = _request(status="approved")
    db = FakeSession([_mapping(row)])
    decided = await _store(FakeSession()).decide(db, CLINIC, row.id, "approved", uuid4(), NOW)  # type: ignore[arg-type]
    assert decided == row
    [(sql, params)] = db.calls
    assert "status = 'pending' AND expires_at > :now" in sql and params["now"] == NOW
    assert await _store(FakeSession()).decide(FakeSession(), CLINIC, row.id, "declined",  # type: ignore[arg-type]
                                              uuid4(), NOW, "duplicate") is None


async def test_purge_passes_the_cut_off() -> None:
    session = FakeSession()
    await _store(session).purge_expired(NOW)
    [(sql, params)] = session.calls
    assert "admin.purge_password_reset_requests" in sql
    assert params["before"] == NOW - PURGE_AFTER and session.committed


def test_store_for_picks_memory_by_default_and_postgres_by_setting() -> None:
    assert isinstance(store_for(Settings(environment="test")), InMemoryPasswordResetStore)
    chosen = store_for(Settings(environment="test", password_help_store="postgres"),
                       FakeDatabase(FakeSession()))  # type: ignore[arg-type]
    assert isinstance(chosen, SqlPasswordResetStore)
    with pytest.raises(RuntimeError, match="needs the database"):
        store_for(Settings(environment="test", password_help_store="postgres"))
